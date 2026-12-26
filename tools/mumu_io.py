"""Input and local evidence for the current solo MuMu run. Never clicks outside the game."""
from pathlib import Path
import json
import os
import time
import cv2 as cv
import numpy as np
from field import ROOT, adb, foreground, connect, capture, normalized, now

OUT = ROOT/'.runtime/live-steps'
STOP = ROOT/'.runtime/STOP-MUMU'


class Paused(RuntimeError):
    pass


class Device:
    def __init__(self):
        connect()
        OUT.mkdir(exist_ok=True)
        self.im = None
        self.size = ()
        self.key = None

    def guard(self):
        if STOP.exists():
            raise Paused('已停止实机输入')
        foreground()

    def log(self, **data):
        with (OUT/'log.jsonl').open('a',encoding='utf8') as stream:
            stream.write(json.dumps(dict(at=now(), **data), ensure_ascii=False)+'\n')

    def read(self, save=True):
        png = capture()
        self.im,w,h=normalized(png)
        self.size=(w,h)
        if self.size != (1920,1080):
            raise Paused('未校准的分辨率')
        self.key=str(time.time_ns()//1_000_000)
        if save:
            cv.imwrite(str(OUT/(self.key+'.png')),self.im,[cv.IMWRITE_PNG_COMPRESSION,2])
            cv.imwrite(str(ROOT/'.runtime/check.png'),self.im)
        return self.im

    def act(self, coords, wait=.47, reason=''):
        self.guard()
        if self.im is None:
            raise Paused('执行前必须获取画面')
        if len(coords) not in (2,5):
            raise ValueError('输入格式错误')
        # All positions are normalized to the MAA viewport. Never tap the exit or account controls.
        for x,y in zip(coords[:4:2],coords[1:4:2]):
            if not (0<x<1280 and 0<y<720) or (x<100 and y<115):
                raise Paused('坐标超出操作区')
        before=self.key
        args=['tap' if len(coords)==2 else 'swipe']
        args += [str(round(z*1.5)) for z in coords[:4]]
        if len(coords)==5:
            args.append(str(coords[4]))
        self.log(before=before, gesture=coords, reason=reason)
        adb('shell','input',*args)
        time.sleep(wait)
        image=self.read()
        self.log(before=before, after=self.key)
        return image


def changed(a,b):
    return float(cv.absdiff(a,b).mean())
