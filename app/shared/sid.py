import copy
import datetime
import os
import time
from threading import Lock


__all__ = (
    "SID",
    "sid",
)


class SID:

    def __init__(
            self,
            **kwargs,
    ):
        super().__init__()
        self._kwargs = copy.deepcopy(kwargs)
        self.lock = Lock()
        # 调整起始年份，使生成的ID首位从1开始
        # 2020年起始，加上10^15后，ID范围在 1xxxxxxxxxxxxxxx
        self.year = self._kwargs.get("year", 2020)
        self.month = self._kwargs.get("month", 1)
        self.day = self._kwargs.get("day", 1)
        self.hour = self._kwargs.get("hour", 12)
        self.minute = self._kwargs.get("minute", 59)
        self.second = self._kwargs.get("second", 59)
        self.epoch = int(
            datetime.datetime(
                year=self.year,
                month=self.month,
                day=self.day,
                hour=self.hour,
                minute=self.minute,
                second=self.second,
            ).timestamp() * 1000
        )
        self.current = self.now()
        self.index = 1
        # 进程 ID（10 位，支持 0-1023）
        self.pid = os.getpid() & 0x3FF

    def now(self):
        return int(time.time() * 1000)

    def new(self):
        """生成唯一ID（固定16位数字，首位为1）
        
        范围：1000000000000000 ~ 1999999999999999
        """
        with self.lock:
            now = self.now()
            if now == self.current:
                self.index += 1
            else:
                self.current = now
                self.index = 1
            
            # 取时间戳（毫秒），但限制范围确保首位为1
            # 使用相对时间戳的低40位（约34年），然后取模限制在 0~0.9*10^15
            timestamp = (self.current - self.epoch) & 0xFFFFFFFFFF
            
            # 组合：10^15 + 后15位（确保首位为1）
            # 使用位运算混合时间戳、进程ID和序列号，然后取低15位
            mixed = ((timestamp << 6) | (self.pid & 0x3F)) ^ (self.index * 0x9E3779B9)
            s = 1000000000000000 + (mixed % 900000000000000)
        
        # 返回整数（16位，首位为1，JavaScript安全）
        return s


sid = SID()

