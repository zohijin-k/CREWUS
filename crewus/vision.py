"""Fixed-layout numeral display recognition; real pixels, no learned weights.
Controlled fixture is not footage of a sports match. No player inference.
"""
import cv2
import numpy as np
from pathlib import Path
from dataclasses import dataclass
import json, time, hashlib, argparse
from collections import deque
from datetime import datetime, timezone
from .domain import ScoreEvent, digest, analyze

WIDTH, HEIGHT, FPS = 640, 360, 10
# Fixed two-digit slots. White digits on a dark panel.
BOXES = [(180,44,36,54),(220,44,36,54),(384,44,36,54),(424,44,36,54)]
FONT = cv2.FONT_HERSHEY_SIMPLEX


def glyph(d):
    patch = np.zeros((54,36), dtype=np.uint8)
    cv2.putText(patch,str(d),(3,43),FONT,1.45,255,3,cv2.LINE_AA)
    return patch


def generate_fixture(out):
    """Self-created video and separate timestamp annotations. 24 score transitions including baseline.
    Blur, brightness variation, short deliberate occlusion; actual encoded MP4 is processed.
    """
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    path = out/'scoreboard.mp4'
    writer = cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*'mp4v'),FPS,(WIDTH,HEIGHT))
    if not writer.isOpened(): raise RuntimeError('video writer unavailable')
    labels=[]; h=a=0
    for i in range(25):
        if i:
            if i % 3 == 0: a+=1
            else: h+=1
        labels.append({'timestamp_ms':i*1500,'home':h,'away':a})
        for j in range(15):
            frame=np.full((HEIGHT,WIDTH,3),(42,65,48),dtype=np.uint8)
            cv2.rectangle(frame,(25,125),(615,343),(70,100,75),2)
            cv2.line(frame,(320,125),(320,343),(210,210,210),2)
            cv2.circle(frame,(40+(i*37+j*11)%560,210+(j%5)*8),7,(220,220,200),-1)
            cv2.rectangle(frame,(120,25),(515,112),(8,8,8),-1)
            cv2.putText(frame,'HOME',(128,39),FONT,.45,(230,230,230),1)
            cv2.putText(frame,'AWAY',(435,39),FONT,.45,(230,230,230),1)
            for d,(x,y,w,z) in zip(f'{h:02}{a:02}',BOXES):
                frame[y:y+z,x:x+w]=cv2.cvtColor(glyph(d),cv2.COLOR_GRAY2BGR)
            cv2.putText(frame,'CREWUS CONTROLLED SYNTHETIC VIDEO',(32,348),FONT,.5,(230,230,230),1)
            if i in (7,19) and j<3: frame[44:98,180:460]=8
            if i%4==1: frame=cv2.GaussianBlur(frame,(3,3),.65)
            if i%5==2: frame=cv2.convertScaleAbs(frame,alpha=.72,beta=12)
            writer.write(frame)
    writer.release()
    (out/'labels.json').write_text(json.dumps(labels,indent=2))
    return path


def recognize(frame):
    if frame.shape[:2] != (HEIGHT,WIDTH): return None
    gray = cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
    digits=[]; scores=[]
    for x,y,w,h in BOXES:
        patch=gray[y:y+h,x:x+w]
        if np.ptp(patch)<65: return None
        # normalize intensity, detect matching actual pixel shapes
        norm=cv2.normalize(patch,None,0,255,cv2.NORM_MINMAX).astype(np.float32)
        ranked=sorted(((float(cv2.matchTemplate(norm,glyph(d).astype(np.float32),cv2.TM_CCOEFF_NORMED)[0,0]),d) for d in range(10)),reverse=True)
        if ranked[0][0]<.82 or ranked[0][0]-ranked[1][0]<.05: return None
        scores.append(ranked[0][0]); digits.append(str(ranked[0][1]))
    return (int(''.join(digits[:2])),int(''.join(digits[2:])),min(scores))

@dataclass(frozen=True)
class Frame:
    timestamp_ms: int
    pixels: np.ndarray

class ReplayAdapter:
    source_kind='replay'
    def __init__(self,path):
        self.path=Path(path); self.source_id=hashlib.sha256(self.path.read_bytes()).hexdigest(); self.capture=cv2.VideoCapture(str(path))
        if not self.capture.isOpened(): raise RuntimeError('cannot decode video')
        self.fps=self.capture.get(cv2.CAP_PROP_FPS)
        if self.fps<=0: raise RuntimeError('unknown FPS')
    def __iter__(self):
        i=0
        try:
            while True:
                ok,frame=self.capture.read()
                if not ok: break
                yield Frame(round(i*1000/self.fps),frame); i+=1
        finally: self.capture.release()

class CameraAdapter:
    source_kind='camera'
    def __init__(self,index=0,consent=False,seconds=15):
        if not consent: raise ValueError('explicit consent required')
        self.source_id=digest(['camera',index,datetime.now(timezone.utc).isoformat()]); self.seconds=seconds
        self.capture=cv2.VideoCapture(index)
        if not self.capture.isOpened(): raise RuntimeError('camera unavailable or permission denied')
        self.capture.set(cv2.CAP_PROP_FRAME_WIDTH,WIDTH); self.capture.set(cv2.CAP_PROP_FRAME_HEIGHT,HEIGHT)
        self.fps=self.capture.get(cv2.CAP_PROP_FPS) or FPS
    def __iter__(self):
        start=time.monotonic()
        try:
            while time.monotonic()-start < self.seconds:
                ok,frame=self.capture.read()
                if not ok: break
                yield Frame(round((time.monotonic()-start)*1000),frame)
        finally: self.capture.release()


def run(adapter,out,content_kind,team_id='demo-team',match_id='demo-match'):
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    clips=out/'clips'; clips.mkdir(exist_ok=True)
    events=[]; evidence=[]; processing=[]; unknown_frames=[]; unknown=0; frames=0; previous=None; candidate=None; streak=0
    buffer=deque(maxlen=max(2,round(.75*adapter.fps))); pending=[]
    start=time.perf_counter()
    for f in adapter:
        t=time.perf_counter(); frames+=1
        result=recognize(f.pixels); processing.append((time.perf_counter()-t)*1000)
        buffer.append(f)
        for item in pending[:]:
            if f.timestamp_ms>item['end']:
                item['writer'].release(); pending.remove(item)
            else: item['writer'].write(f.pixels); item['ref']['last_ms']=f.timestamp_ms; item['ref']['frames']+=1
        if result is None:
            unknown+=1; unknown_frames.append({'timestamp_ms':f.timestamp_ms,'observation':None,'reason':'uncertain_or_unsupported_display'}); candidate=None; streak=0; continue
        score=result[:2]
        if score==candidate: streak+=1
        else: candidate=score; streak=1
        if streak<2 or score==previous: continue
        previous=score
        eid=digest([team_id,match_id,adapter.source_id,f.timestamp_ms,'clip']); file=clips/f'{eid[:16]}.mp4'
        writer=cv2.VideoWriter(str(file),cv2.VideoWriter_fourcc(*'mp4v'),adapter.fps,(WIDTH,HEIGHT))
        if not writer.isOpened(): raise RuntimeError('clip writer unavailable')
        for b in buffer: writer.write(b.pixels)
        ref={'evidence_id':eid,'file':str(file.relative_to(out)),'first_ms':buffer[0].timestamp_ms,'last_ms':f.timestamp_ms,'frames':len(buffer)}
        evidence.append(ref); pending.append({'writer':writer,'end':f.timestamp_ms+500,'ref':ref})
        events.append(ScoreEvent(team_id,match_id,adapter.source_id,adapter.source_kind,content_kind,f.timestamp_ms,*score,round(result[2],4),eid))
    for item in pending: item['writer'].release()
    for ref in evidence:
        file=out/ref['file']; ref['sha256']=hashlib.sha256(file.read_bytes()).hexdigest()
        cap=cv2.VideoCapture(str(file)); decoded=0
        while cap.read()[0]: decoded+=1
        cap.release(); ref['decoded_frames']=decoded
        if decoded!=ref['frames']: raise RuntimeError('clip frame count mismatch')
    elapsed=time.perf_counter()-start
    metric={'frames':frames,'unknown_frames':unknown,'declared_fps':adapter.fps,'elapsed_seconds':elapsed,'offline_frames_per_second':frames/elapsed if elapsed else 0,
            'recognition_ms_p50':float(np.percentile(processing,50)) if frames else None,'recognition_ms_p95':float(np.percentile(processing,95)) if frames else None,
            'source_kind':adapter.source_kind,'content_kind':content_kind}
    report={'metrics':metric,'events':[e.to_dict() for e in events],'evidence':evidence,'unknown_observations':unknown_frames,'analytics':analyze(events,team_id,match_id)}
    (out/'pipeline.json').write_text(json.dumps(report,indent=2)); return report


def evaluate(report,labels):
    remaining=list(labels); delays=[]; fp=0
    for e in report['events']:
        match=next((l for l in remaining if (l['home'],l['away'])==(e['home'],e['away']) and 0<=e['timestamp_ms']-l['timestamp_ms']<=1000),None)
        if match: remaining.remove(match); delays.append(e['timestamp_ms']-match['timestamp_ms'])
        else: fp+=1
    tp=len(delays); fn=len(remaining)
    return {'labels':len(labels),'tp':tp,'fp':fp,'fn':fn,'precision':tp/(tp+fp) if tp+fp else None,'recall':tp/(tp+fn) if tp+fn else None,
            'media_detection_delay_ms_p50':float(np.percentile(delays,50)) if delays else None,'media_detection_delay_ms_p95':float(np.percentile(delays,95)) if delays else None,
            'unmatched_labels':remaining,'note':'Media offset lag, not measured live wall-clock latency.'}

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--fixture',default='fixtures/generated'); p.add_argument('--out',default='artifacts/run-video'); p.add_argument('--replay'); p.add_argument('--camera',type=int); p.add_argument('--consent',action='store_true'); p.add_argument('--content-kind',choices=['synthetic','consented'],default='synthetic'); args=p.parse_args()
    if args.camera is not None: rep=run(CameraAdapter(args.camera,args.consent),args.out,'consented')
    elif args.replay:
        if args.content_kind=='consented' and not args.consent: p.error('consented input requires --consent')
        rep=run(ReplayAdapter(args.replay),args.out,args.content_kind)
    else:
        path=generate_fixture(args.fixture); rep=run(ReplayAdapter(path),args.out,'synthetic'); ev=evaluate(rep,json.loads((Path(args.fixture)/'labels.json').read_text())); (Path(args.out)/'evaluation.json').write_text(json.dumps(ev,indent=2)); print(json.dumps(ev,indent=2))
    print(json.dumps(rep['metrics'],indent=2))
