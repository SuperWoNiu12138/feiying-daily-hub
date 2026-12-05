"""Read-only helpers for exact navigation labels, never equipment or spending."""
import re

from .session import Word, text_forms


def navigation_labels(words, pattern, rect, threshold=.9):
    """Join at most four adjacent same-line OCR boxes, preserving ambiguity.

    No fuzzy spelling, numeric substitutions, lowered scores or cross-frame
    aggregation. A whole label and a separate split label remain two targets.
    """
    x1, y1, x2, y2 = rect
    scoped = [w for w in words if w.score >= threshold and w.box[2] > 0 and w.box[3] > 0
              and x1 <= w.box[0] and y1 <= w.box[1]
              and w.box[0]+w.box[2] <= x2 and w.box[1]+w.box[3] <= y2]
    result = []
    for start in scoped:
        chain = [start]
        for _ in range(4):
            text = ''.join(re.sub(r'\s+', '', w.text) for w in chain)
            form = next((f for f in text_forms(text) if re.fullmatch(pattern, f)), None)
            if form is not None:
                if len(chain) == 1 and form == text:
                    result.append(start)
                else:
                    left = min(w.box[0] for w in chain)
                    top = min(w.box[1] for w in chain)
                    right = max(w.box[0]+w.box[2] for w in chain)
                    bottom = max(w.box[1]+w.box[3] for w in chain)
                    result.append(Word(form, (left, top, right-left, bottom-top),
                                       min(w.score for w in chain)))
                break
            last = chain[-1]
            x, y, width, height = last.box
            adjacent = [w for w in scoped if 0 <= w.box[0]-(x+width) <= min(height, w.box[3])*.75
                        and abs((w.box[1]+w.box[3]/2)-(y+height/2)) <= min(height, w.box[3])*.3
                        and .6 <= w.box[3]/height <= 1.6]
            if len(adjacent) != 1:
                break
            chain.append(adjacent[0])
    return result
