"""Fast page anchors + MaaFW OCR on the same immutable raw frame."""
import json
from pathlib import Path

import cv2
import numpy as np
from maa.pipeline import JOCR
from maa.resource import Resource
from maa.tasker import Tasker

from device import ROOT, check_job


def crop(image, rect):
    x, y, w, h = rect
    return image[y:y+h, x:x+w]


def fingerprint(image, rect):
    patch = crop(image, rect)
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (17, 8), interpolation=cv2.INTER_AREA).astype(int)
    bits = np.packbits(np.diff(small, axis=1) > 5).tobytes().hex()
    return bits, [round(c) for c in cv2.mean(patch)[:3]]


def single_ten_price(image):
    # Check the full field on the final frame too. OCR may see a trailing zero.
    _, cols = (image[581:606, 1106:1241].max(axis=2) < 180).nonzero()
    return bool(len(cols) and cols.min() >= 49 and cols.max() <= 66)


class Vision:
    def __init__(self, device):
        self.anchors = json.loads(Path(__file__).with_name("anchors.json").read_text("utf8"))
        r = Resource()
        r.use_cpu()
        for bundle in ("resource", "resource_mgg"):
            check_job(r.post_bundle(ROOT / bundle))
        self.tasker = Tasker()
        if not self.tasker.bind(r, device.ctrl):
            raise RuntimeError("无法绑定 MGG 资源")
        self.logo = cv2.imread(str(ROOT / "resource_mgg/image/title.png"), 0)
        self.select = cv2.imread(str(ROOT / "resource_mgg/image/template_1776268582714.png"))

    def event_options(self, image):
        """Locate the right edge of each selectable maze option as the box moves."""
        rect = (1152, 232, 128, 425)
        scores = cv2.matchTemplate(crop(image, rect), self.select, cv2.TM_CCOEFF_NORMED)
        peaks = scores.max(axis=1)
        positions = []
        for y in np.flatnonzero(peaks >= .93):
            if positions and y-positions[-1] < 45:
                if peaks[y] > peaks[positions[-1]]:
                    positions[-1] = y
            else:
                positions.append(y)
        return [int(y)+rect[1]+38 for y in positions]

    def match(self, image, name):
        if name == "explore_status" and self.match(image, "helper_status"):
            return True
        if name == "ten_zero" and not single_ten_price(image):
            return False
        if name == "overlay_x":
            # The white X sits directly over changing reward artwork.
            patch = crop(image, (1218, 25, 38, 36))
            white = cv2.inRange(patch, (239, 239, 239), (255, 255, 255))
            bits, _ = fingerprint(image, self.anchors["relic_x"][0])
            return (230 < cv2.countNonZero(white) < 700 and
                    (int(bits, 16) ^ int(self.anchors["relic_x"][1], 16)).bit_count() <= 18)
        if name == "story_choices":
            # Two wide pink dialogue buttons, separated by a gap.
            b, g, r = cv2.split(image[298:420, 645:1230].astype("int16"))
            pink = (r > 185) & (r-g > 55) & (b-g > 18) & (r-b > 30)
            return (pink[:40].mean() > .75 and pink[82:].mean() > .75
                    and pink[56:68].mean() < .45)
        if name == "event_options":
            return bool(self.event_options(image))
        if name == "title":
            gray = cv2.cvtColor(image[:145, :535], cv2.COLOR_BGR2GRAY)
            return cv2.minMaxLoc(cv2.matchTemplate(gray, self.logo, 5))[1] > .74
        rect, bits, colors = self.anchors[name]
        actual, avg = fingerprint(image, rect)
        if name == "score" and self.match(image, "ranking"):
            # The score heading is translucent over the winning character.
            return (int(actual, 16) ^ int(bits, 16)).bit_count() <= 18
        return (max(abs(a-b) for a, b in zip(avg, colors)) <= 14 and
                (int(actual, 16) ^ int(bits, 16)).bit_count() <= 12)

    def read(self, image, roi, *, line=False, threshold=.83):
        job = self.tasker.post_recognition("OCR", JOCR(roi=roi, only_rec=line), image)
        try:
            detail = check_job(job).get()
            results = detail.nodes[0].recognition.all_results
            return "".join(item.text for item in results if item.score >= threshold).replace(" ", "")
        finally:
            if job.done:
                self.tasker.clear_cache()
