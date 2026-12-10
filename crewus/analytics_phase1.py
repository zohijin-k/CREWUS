"""Phase 1 objective score display facts, independent of any coach or model.

A contiguous run is a run in observed one-point display transitions, NOT proof of
rallies, player technique, tactical effectiveness, causes, or official game state.
Unknown/discontinuity breaks the run rather than assuming the missing score.
"""
from .domain import analyze


def analyze_observation_sequence(events, team_id):
    stats = analyze(events, team_id)
    rows = sorted({event.event_id:event for event in events if event.team_id == team_id}.values(),
                  key=lambda event:event.timestamp_ms)
    side = None
    count = 0
    longest = {"home":0, "away":0}
    recent=[]
    for previous,current in zip(rows, rows[1:]):
        step=(current.home-previous.home,current.away-previous.away)
        current_side = {(1,0):"home",(0,1):"away"}.get(step)
        recent.append(current_side or "unknown")
        if current_side is None:
            side,count=None,0
        elif current_side==side:
            count+=1
        else:
            side,count=current_side,1
        if side:
            longest[side]=max(longest[side],count)
    stats["latest_contiguous_display_run"]={"side":side,"observed_transitions":count}
    stats["longest_contiguous_display_runs"]=longest
    stats["recent_display_transitions"]=recent[-5:]
    stats["warnings"].append("Display scoring runs are observed transitions only; gaps break runs and technique remains unknown.")
    return stats
