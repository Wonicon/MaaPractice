"""Advance the horizontal event story map from the current game screen."""
import re
import time

from runner import Stop, log

ENTRY = "event_header event_first event_access"
PLAY = "story_header story_scenario story_play"
BATTLE = "story_header story_battle story_start"
CLEAR = "story_header story_clear"
FORMATION = "maze_formation story_first_reward attack house"
VICTORY = "report next"
REWARD = "received ok"
TOOLS = "story_tools"
FAST = "story_close story_fast"
CHOICES = "story_close story_choices"
FAST_ON = "story_close story_fast_on"
PLAYBACK = (CHOICES, FAST, FAST_ON, REWARD)
STAGE = (1105, 602, 85, 38)


def run(r, *, chapter="1", on_stage=None):
    previous = None
    pages = (CLEAR, ENTRY, PLAY, BATTLE, TOOLS, *PLAYBACK, VICTORY)
    for _ in range(80):
        page, image = r.wait(*pages, timeout=90)
        if page == CLEAR:
            if r.v.read(image, (1049, 645, 202, 48), line=True) != "CLEAR":
                raise Stop("未能复核活动通关标记")
            log("story_clear", last_stage=previous)
            return
        if page == ENTRY:
            if previous:
                raise Stop("返回活动首页，尚未确认通关")
            r.nav(ENTRY, (1184, 190), PLAY, BATTLE, CLEAR)
        elif page in (PLAY, BATTLE):
            stage = r.v.read(image, STAGE, line=True)
            # A background stroke beside the stage number can read as a leading dash.
            if re.fullmatch(rf"-{chapter}-[1-9][0-9]?", stage):
                narrow = r.v.read(image, (1114, 604, 66, 32), line=True)
                if stage == "-" + narrow:
                    stage = narrow
            if not re.fullmatch(rf"{chapter}-[1-9][0-9]?", stage):
                raise Stop("无法确认活动关卡编号")
            if previous and int(stage[2:]) != int(previous[2:]) + 1:
                raise Stop("活动关卡未按顺序推进 " + stage)
            if on_stage:
                on_stage(stage)
            log("story_stage", stage=stage, page=page)
            previous = stage
            if page == PLAY:
                r.nav(PLAY, (1150, 670), TOOLS, *PLAYBACK, extra=[STAGE], timeout=40)
            else:
                _, formation = r.nav(BATTLE, (1150, 670), FORMATION, extra=[STAGE])
                r.send(FORMATION, formation, (1162, 677))
                r.wait(VICTORY, timeout=180)
        elif page == TOOLS:
            r.nav(TOOLS, (1236, 42), *PLAYBACK)
        elif page in (FAST, FAST_ON):
            if page == FAST:
                r.nav(FAST, (837, 42), FAST_ON, CHOICES, REWARD)
            r.wait(CHOICES, REWARD, timeout=240)
        elif page == CHOICES:
            r.send(CHOICES, image, (780, 318))
            time.sleep(1)
            r.wait(*PLAYBACK, timeout=240)
        elif page == REWARD:
            r.send(REWARD, image, (640, 649))
        elif page == VICTORY:
            r.send(VICTORY, image, (1154, 666))
        time.sleep(1)
    raise Stop("活动剧情步骤达到上限")
