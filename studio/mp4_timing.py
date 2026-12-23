"""Keep the source presentation duration when the MP4 muxer rounds its edit."""

from struct import unpack


def boxes(file, start, end):
    while start + 8 <= end:
        file.seek(start)
        size, kind = unpack(">I4s", file.read(8))
        header = 8
        if size == 1:
            size, = unpack(">Q", file.read(8))
            header = 16
        if size == 0:
            size = end - start
        if not header <= size <= end - start:
            raise ValueError("无法读取压制文件的 MP4 box")
        yield kind, (start+header, start+size)
        start += size


def integer(file, offset, length, signed=False):
    file.seek(offset)
    return int.from_bytes(file.read(length), "big", signed=signed)


def put(file, offset, length, value):
    file.seek(offset)
    file.write(value.to_bytes(length, "big"))


def apply_video_edit(path, expected_duration, actual_duration):
    """Adjust the final video edit without touching samples, timestamps or audio."""
    with path.open("r+b") as file:
        moov = dict(boxes(file, 0, path.stat().st_size))[b"moov"]
        content = list(boxes(file, *moov))
        mvhd, _ = dict(content)[b"mvhd"]
        movie_v1 = integer(file, mvhd, 1) == 1
        scale_offset = mvhd + (20 if movie_v1 else 12)
        scale = integer(file, scale_offset, 4)
        correction = (expected_duration - actual_duration) * scale
        if correction.denominator != 1:
            raise ValueError("MP4 影片时间基无法精确表示输入视频时长")
        track_durations = []
        edited = False
        for kind, box in content:
            if kind != b"trak":
                continue
            children = dict(boxes(file, *box))
            tkhd, _ = children[b"tkhd"]
            v1 = integer(file, tkhd, 1) == 1
            header_duration = tkhd+(28 if v1 else 20)
            header_size = 8 if v1 else 4
            ticks = integer(file, header_duration, header_size)
            hdlr, _ = dict(boxes(file, *children[b"mdia"]))[b"hdlr"]
            file.seek(hdlr+8)
            if file.read(4) == b"vide":
                if edited:
                    raise ValueError("压制文件存在多个视频轨")
                elst, end = dict(boxes(file, *children[b"edts"]))[b"elst"]
                entry_size = 8 if integer(file, elst, 1) == 1 else 4
                entries = integer(file, elst+4, 4)
                last = elst + 8 + (entries-1)*(2*entry_size+4)
                if not entries or last+2*entry_size+4 > end or integer(file, last+entry_size, entry_size, True) < 0:
                    raise ValueError("无法校正输出视频轨的 MP4 播放时长")
                duration = integer(file, last, entry_size) + int(correction)
                if duration <= 0:
                    raise ValueError("校正后的 MP4 播放时长无效")
                put(file, last, entry_size, duration)
                ticks += int(correction)
                put(file, header_duration, header_size, ticks)
                edited = True
            track_durations.append(ticks)
        if not edited:
            raise ValueError("压制文件没有可校正的视频轨")
        put(file, scale_offset+4, 8 if movie_v1 else 4, max(track_durations))


def extend_decode_tail(path, actual, expected):
    """Extend only an isolated last decode delta in a freshly muxed MP4.

    An edit cannot extend past the media duration. With VFR and reordered
    frames the decode table can end a fraction of a frame too early.
    No sample start, composition offset, payload or audio track is changed.
    """
    with path.open("r+b") as file:
        moov = dict(boxes(file, 0, path.stat().st_size))[b"moov"]
        for kind, track in boxes(file, *moov):
            if kind != b"trak":
                continue
            media = dict(boxes(file, *dict(boxes(file, *track))[b"mdia"]))
            file.seek(media[b"hdlr"][0] + 8)
            if file.read(4) != b"vide":
                continue
            header, _ = media[b"mdhd"]
            size = 8 if integer(file, header, 1) == 1 else 4
            scale_field = header + 4 + size * 2
            scale = integer(file, scale_field, 4)
            duration = integer(file, scale_field + 4, size)
            table = dict(boxes(file, *media[b"minf"]))[b"stbl"]
            start, end = dict(boxes(file, *table))[b"stts"]
            runs = integer(file, start + 4, 4)
            if not runs or start + 8 + runs * 8 != end or integer(file, end - 8, 4) != 1:
                return False
            delta = integer(file, end - 4, 4)
            extra = (expected - actual) * scale
            if duration != actual * scale or extra.denominator != 1 or not 0 < extra < delta:
                return False
            put(file, end - 4, 4, delta + int(extra))
            put(file, scale_field + 4, size, duration + int(extra))
            return True
    return False
