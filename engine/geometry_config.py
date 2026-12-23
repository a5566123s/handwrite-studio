from math import ceil, tau


import numpy as np

def resample(line, step):
    points = np.asarray(line.coords)
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    knots = np.r_[0, lengths.cumsum()]
    stations = np.concatenate([
        np.linspace(lo,hi,ceil((hi-lo)/step)+1)[:-1] for lo,hi in zip(knots,knots[1:])
    ]+[knots[-1:]])

    def positions(s):
        return np.column_stack([np.interp(s,knots,axis) for axis in points.T])

    centers = positions(stations)
    tangents = positions(stations+step/2)-positions(stations-step/2)
    zero = np.linalg.norm(tangents,axis=1) < 1e-9
    tangents[zero] = np.gradient(centers,axis=0)[zero]
    tangents /= np.linalg.norm(tangents,axis=1,keepdims=True)
    return stations,centers,tangents


def apply_parameters(render, config):
    gold, sweep = config["gold"], config["sweep"]
    width = render.width_sweep
    width.STEP = sweep["step"]
    width.SIDES = sweep["sides"]
    width.FIT_MARGIN = sweep["fit_margin"]
    width.MAX_FIT_PASSES = sweep["max_fit_passes"]
    width.ANGLES = np.linspace(0,tau,width.SIDES,endpoint=False)
    width.COS, width.SIN = np.cos(width.ANGLES),np.sin(width.ANGLES)
    if width.STEP != 1:
        render.stock_sample = lambda line: resample(line,width.STEP)
