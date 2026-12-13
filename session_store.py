# -*- coding: utf-8 -*-
"""会话状态存储（单进程内存版）"""


class Session:
    def __init__(self):
        self.identity = "应届生"
        self.industry = ""
        self.job = ""
        self.current_q = None
        self.hint_level = 1
        self.weak = []          # 薄弱题目标题
        self.history = []       # 答题历史
        self.last_q_title = ""

    def reset_profile(self, identity, industry, job):
        self.identity = identity
        self.industry = industry
        self.job = job
        self.current_q = None
        self.hint_level = 1

    def add_history(self, record):
        self.history.append(record)

    def add_weak(self, title):
        if title not in self.weak:
            self.weak.append(title)

    def remove_weak(self, title):
        if title in self.weak:
            self.weak.remove(title)


global_session = Session()
