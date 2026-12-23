import re

def cs(value):
    hours, minutes, seconds, fraction = map(int, re.split(r'[:.]', value))
    return ((hours*60+minutes)*60+seconds)*100+fraction

TAG = re.compile(r'\\(kf|ko|K|k)\s*(\d+)')
HAN = re.compile('[一-鿿]')


def windows(text, start, stop, temporary=False):
    groups = [[None,'']]
    for token in re.split(r'(\{[^}]*\})', text):
        if token.startswith('{'):
            for kind, value in TAG.findall(token):
                groups.append([int(value),''])
        else:
            groups[-1][1] += re.sub(r'\\[hNn]', ' ', token)
    temporary = temporary or len(groups)==1
    if temporary:
        groups = [[stop-start, ''.join(t for _,t in groups)]]
    result = []
    for duration, chars in groups:
        duration = duration or 0
        for i,c in enumerate(chars):
            result.append((c,start+i*duration//len(chars),start+(i+1)*duration//len(chars)))
        start += duration
    if start>stop:
        raise ValueError(text)
    return result,temporary
