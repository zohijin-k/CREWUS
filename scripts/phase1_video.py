"""Operator CLI for controlled/authorized video OCR; run as python -m scripts.phase1_video."""
import argparse
import json
from pathlib import Path
from datetime import datetime, timezone

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from crewus.vision_phase1 import NativeVision, TesseractVision, ScoreROI, run, evaluate, camera_status
from crewus.vision import ReplayAdapter, CameraAdapter

W, H, FPS = 864, 480, 10
HOME = ScoreROI(.145, .075, .22, .216)
AWAY = ScoreROI(.635, .075, .22, .216)
FONT_DIR = Path('/System/Library/Fonts/Supplemental')


def generate_controlled_video(directory, *, calibration=False, scenario=None):
    """Ground truth generated independently of the OCR engine and passed only to evaluate.

    This is not footage of an actual match. Uses different fonts/layout/contrast
    from Phase0's template fixture, with a separate holdout font and transformations.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if scenario not in (None,'workflow','workflow_profile_compare') or (scenario and calibration): raise ValueError('invalid controlled scenario')
    path = directory/(f'{scenario}.mp4' if scenario else ('calibration.mp4' if calibration else 'holdout.mp4'))
    clear_font=calibration or bool(scenario)
    font = ImageFont.truetype(str(FONT_DIR/('Arial Bold.ttf' if clear_font else 'Georgia Bold.ttf')), 72)
    labels = []
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'mp4v'), FPS, (W,H))
    if not writer.isOpened(): raise RuntimeError('video writer unavailable')
    h = a = 0
    try:
        for i in range(7 if calibration else 25):
            if i:
                if scenario:
                    # Controlled scoring run, distinct from the independent OCR holdout.
                    # The model receives only observed transitions, not these ground-truth labels.
                    if i<=12 or i in (17,18): h+=1
                    else: a+=1
                elif (i%5 in (0,2)) if calibration else (i%7 in (1,2,5)): a += 1
                else: h += 1
            labels.append({'timestamp_ms':i*1800, 'home':h,'away':a})
            # independent application-like scoreboard built with Pillow system fonts.
            color = (242,245,248) if clear_font else (24,28,31)
            background = (21,24,28) if clear_font else (226,233,227)
            picture = Image.new('RGB', (W,H), (52,75,63))
            draw = ImageDraw.Draw(picture)
            draw.rounded_rectangle((94,19,770,145),radius=18,fill=background)
            for roi, score in zip((HOME,AWAY),(h,a)):
                center = ((roi.x+roi.width/2)*W, (roi.y+roi.height/2)*H)
                draw.text(center,str(score),font=font,fill=color,anchor='mm')
            frame = cv2.cvtColor(np.array(picture),cv2.COLOR_RGB2BGR)
            cv2.line(frame,(W//2,172),(W//2,H-34),(170,210,230),2)
            cv2.rectangle(frame,(28,172),(W-28,H-36),(165,200,180),2)
            cv2.putText(frame,('CREWUS SECOND CONTROLLED REPLAY - NOT A MATCH' if scenario=='workflow_profile_compare' else 'CREWUS CONTROLLED SCORE RUN - NOT A MATCH') if scenario else 'CREWUS CONTROLLED OCR VIDEO - NOT A MATCH',(30,H-10),
                        cv2.FONT_HERSHEY_SIMPLEX,.65,(240,240,240),1)
            for j in range(18):
                f = frame.copy()
                if not clear_font:
                    # Motion and mild projective deformation, fonts/positions held stable by scenario.
                    dx = (i%3)-1
                    corners=np.float32([[0,0],[W-1,0],[W-1,H-1],[0,H-1]])
                    destination=np.float32([[3+dx,2],[W-4,5+dx],[W-2,H-3],[2,H-6]])
                    f=cv2.warpPerspective(f,cv2.getPerspectiveTransform(corners,destination),(W,H),
                                          borderMode=cv2.BORDER_REPLICATE)
                    if i in (6,14,22) and j<4:
                        # deliberately occlude both ROIs; OCR must not invent numbers.
                        cv2.rectangle(f,(116,29),(748,140),(190,190,190),-1)
                    if i%4==1: f=cv2.GaussianBlur(f,(5,5),1.05)
                    if i%4==2: f=cv2.convertScaleAbs(f,alpha=.70,beta=18)
                cv2.circle(f,(60+(i*41+j*13)%(W-120),230+(j%5)*12),9,(220,218,220),-1)
                writer.write(f)
    finally:
        writer.release()
    (directory/'labels.json').write_text(json.dumps(labels,indent=2))
    (directory/'roi.json').write_text(json.dumps({'home':HOME.__dict__,'away':AWAY.__dict__,
        'content_kind':'synthetic','font':'Arial Bold' if clear_font else 'Georgia Bold','scenario':scenario or ('calibration' if calibration else 'holdout'),
        'note':'No actual match footage; independently rendered controlled holdout.'},indent=2))
    return path, labels


def validate_labels(rows):
    if not isinstance(rows,list) or not rows:
        raise ValueError('labels must be a nonempty list of score annotations')
    last = -1
    for x in rows:
        if not isinstance(x,dict) or any(type(x.get(k)) is not int for k in ('timestamp_ms','home','away')):
            raise ValueError('label fields must be integer timestamp_ms/home/away')
        if x['timestamp_ms'] <= last or min(x['home'],x['away'])<0 or max(x['home'],x['away'])>99:
            raise ValueError('label order/range invalid')
        last = x['timestamp_ms']
    return rows


def main(argv=None):
    parser=argparse.ArgumentParser()
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--calibration',action='store_true')
    source.add_argument('--holdout',action='store_true')
    source.add_argument('--replay',type=Path,help='Operator-declared authorized recorded footage, not a rendered fixture.')
    source.add_argument('--controlled-replay',type=Path,help='Previously rendered controlled video; always marked synthetic.')
    source.add_argument('--camera',type=int)
    source.add_argument('--camera-status',action='store_true')
    parser.add_argument('--out',type=Path,default=Path('artifacts/run-phase1-video'))
    parser.add_argument('--home-roi',type=ScoreROI.parse)
    parser.add_argument('--away-roi',type=ScoreROI.parse)
    parser.add_argument('--labels',type=Path)
    parser.add_argument('--ocr',choices=('tesseract','native'), default='tesseract')
    parser.add_argument('--sample-ms',type=int,default=200)
    parser.add_argument('--team-id',default='demo-team')
    parser.add_argument('--match-id',default='demo-match')
    parser.add_argument('--seconds',type=int,default=20)
    parser.add_argument('--consent',action='store_true',
                        help='Confirm rights to process/store the source and subjects. Never auto-grants OS permission.')
    args=parser.parse_args(argv)
    args.out.mkdir(parents=True,exist_ok=True)
    if args.camera_status:
        result={'checked_at':datetime.now(timezone.utc).isoformat(),'authorization':camera_status(),
                'device_capture_attempted':False,'frames_stored':0,'frames_transmitted':0}
        (args.out/'camera-authorization.json').write_text(json.dumps(result,indent=2))
        print(json.dumps(result,indent=2))
        return result
    supplied=args.replay is not None or args.camera is not None
    if supplied and (not args.consent or not args.home_roi or not args.away_roi):
        parser.error('actual source requires --consent and both verified normalized score ROIs')
    if args.controlled_replay and (not args.home_roi or not args.away_roi):
        parser.error('controlled replay requires both verified normalized score ROIs')
    if args.seconds<=0 or args.seconds>300: parser.error('--seconds must be 1..300')
    labels=None
    if args.camera is not None:
        status=camera_status()
        if status!='authorized':
            result={'authorization':status,'device_capture_attempted':False,'frames_stored':0}
            (args.out/'camera-authorization.json').write_text(json.dumps(result,indent=2))
            parser.error('camera access unavailable; grant app permission in System Settings > Privacy & Security > Camera')
        # This starts the camera only with explicit operator consent + OS authorization.
        adapter=CameraAdapter(args.camera,consent=True,seconds=args.seconds)
    elif args.replay or args.controlled_replay:
        adapter=ReplayAdapter(args.replay or args.controlled_replay)
    else:
        video,labels=generate_controlled_video(args.out/'fixture',calibration=args.calibration)
        adapter=ReplayAdapter(video)
    if args.labels:
        labels=validate_labels(json.loads(args.labels.read_text()))
    ocr_engine=TesseractVision if args.ocr=='tesseract' else NativeVision
    with ocr_engine(args.home_roi or HOME, args.away_roi or AWAY) as recognizer:
        report=run(adapter,args.out,'consented' if supplied else 'synthetic',recognizer,
                   team_id=args.team_id,match_id=args.match_id,sample_ms=args.sample_ms,
                   consent=args.consent if supplied else False)
    if labels:
        ev=evaluate(report,validate_labels(labels))
        (args.out/'evaluation.json').write_text(json.dumps(ev,indent=2))
        print(json.dumps({k:ev[k] for k in ('labels','tp','fp','fn','precision','recall',
               'media_detection_delay_ms_p50','media_detection_delay_ms_p95','unknown_reason_counts','input_kind')},indent=2))
    else:
        (args.out/'evaluation.json').write_text(json.dumps({'status':'blocked_no_ground_truth',
                      'note':'No independent labels; precision/recall not measured.'},indent=2))
    print(json.dumps(report['metrics'],indent=2))
    return report


if __name__=='__main__':
    main()
