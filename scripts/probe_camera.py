"""Read-only live camera availability probe. No frame is stored or transmitted."""
import argparse,json,time
import cv2
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument('--consent',action='store_true'); p.add_argument('--index',type=int,default=0); a=p.parse_args()
if not a.consent: p.error('explicit camera consent required; point camera toward approved scoreboard only')
cap=cv2.VideoCapture(a.index); opened=cap.isOpened(); count=0; shape=None; t=time.monotonic()
try:
    while opened and time.monotonic()-t<2:
        ok,frame=cap.read()
        if not ok: break
        count+=1; shape=list(frame.shape)
finally: cap.release()
row={'opened':opened,'frames_read':count,'last_shape':shape,'elapsed_seconds':time.monotonic()-t,'content_saved':False,'note':'Device probe only; no scored observations.'}
Path('artifacts/camera-probe.json').write_text(json.dumps(row,indent=2)); print(row)
