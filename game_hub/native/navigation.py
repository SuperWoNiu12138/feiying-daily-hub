"""Shared navigation evidence; game-specific controls remain in their adapters."""
from contextlib import contextmanager
import hashlib
import json
import re

from .session import Attention, Cancelled


class Navigation:
    def __init__(self, ui, game, target):
        self.ui, self.session = ui, ui.s
        self.target = {key: target[key] for key in ('value', 'name', 'category', 'region') if key in target}
        suffix = hashlib.sha256(str(target['value']).encode()).hexdigest()[:12]
        self.prefix = f'navigation-{game}-{suffix}'
        self.steps = []

    def save(self):
        directory = getattr(self.session, 'directory', None)
        if directory is not None:
            # Persist at each boundary, so an interrupted route retains its last step.
            path = directory / (self.prefix + '.json')
            temporary = path.with_suffix('.json.tmp')
            temporary.write_text(json.dumps({'schema': 1, 'frame_policy': 'last-observed',
                                            'target': self.target, 'steps': self.steps},
                                           ensure_ascii=False, indent=2), encoding='utf-8')
            temporary.replace(path)

    def capture(self, index, phase):
        name = f'{self.prefix}-{index:02d}-{phase}'
        evidence = getattr(self.session, 'evidence', None)
        if evidence is not None:
            evidence(name)
        directory = getattr(self.session, 'directory', None)
        return name if directory is not None and (directory / (name + '.png')).is_file() else None

    @contextmanager
    def step(self, key, label):
        if not re.fullmatch('[a-z][a-z0-9-]*', key):
            raise ValueError('Invalid navigation step key')
        record = {'key': key, 'label': label, 'status': 'running'}
        self.steps.append(record)
        index = len(self.steps)
        try:
            self.ui.log('导航：' + label)
            record['before'] = self.capture(index, 'before')
            self.save()
            yield record
            record['after'] = self.capture(index, 'after')
            record['status'] = 'succeeded'
            self.save()
        except Exception as exc:
            record['status'] = 'cancelled' if isinstance(exc, Cancelled) else 'needs_attention'
            record['error'] = str(exc)
            record['error_type'] = type(exc).__name__
            try:
                record['failure'] = self.capture(index, 'failure')
            except Exception as evidence_error:
                record['evidence_error'] = type(evidence_error).__name__
            try:
                self.save()
            except Exception:
                record['trace_error'] = True
            if record.get('evidence_error') or record.get('trace_error'):
                # Even a broken evidence/log sink must retain the original exception.
                try:
                    self.ui.log('导航证据保存失败；原始错误：' + str(exc))
                except Exception:
                    pass
            raise


def row_destination(ui, title_pattern, title_rect, button_pattern, button_x, *,
                    top_margin=0, bottom_margin=160, max_title_y=800, bottom=920):
    """Bind a unique entry to its title in the same observed frame, without input."""
    titles = ui.targets(title_pattern, title_rect)
    if len(titles) > 1:
        raise Attention('导航目标卡片不唯一，未选择入口')
    if not titles or titles[0].box[1] > max_title_y:
        return None
    title = titles[0]
    y = title.box[1]
    buttons = ui.targets(button_pattern, (button_x[0], max(title_rect[1], y-top_margin),
                                          button_x[1], min(bottom, y+bottom_margin)))
    if len(buttons) != 1:
        raise Attention('目标所在行没有唯一入口，未猜选其他行')
    return title, buttons[0]
