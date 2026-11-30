# SPDX-License-Identifier: Apache-2.0
"""Sample-level reference model of Space Brain, pure Python.

Normal operation follows sim/gen_vectors.py golden_model. The self-test branch
(uio_in[7:5] = 100) describes the mode added in V1.1.
"""


class RefModel:
    """Sample-level reference for Space Brain V1.1: call sample() once per valid sample."""

    def __init__(self):
        self.prev = 0                 # voted previous sample
        self.v = [0, 0, 0]            # membrane of replicas A, B, C

    def sample(self, x, cfg):
        """x = ui_in, cfg = uio_in[7:1]. Returns the uo_out value right after the update."""
        dth, lsh, sel = cfg & 0xF, (cfg >> 4) & 3, (cfg >> 6) & 1
        a, b, c = self.v
        voted = (a & b) | (b & c) | (a & c)
        spike = 0
        if sel == 1 and lsh == 0:     # self-test: selected replicas load x, nothing else moves
            self.v = [x if (dth >> i) & 1 else self.v[i] for i in range(3)]
        else:
            spike = int(abs(x - self.prev) >= 2 * dth)
            leak = voted >> (lsh + 1)
            if voted > 0 and leak == 0:
                leak = 1
            self.v = [min(255, voted - leak + 24 * spike)] * 3
            self.prev = x
        return self.uo_out(cfg, spike)

    def uo_out(self, cfg, spike=0):
        """The uo_out value for the current state. The spike bit is high for one clock only."""
        th = 128 if (cfg >> 6) & 1 else 64
        alarm = [int(v >= th) for v in self.v]
        voted_alarm = int(sum(alarm) >= 2)
        flag = int(len(set(self.v)) > 1)
        return (self.v[0] & 0xF0) | (spike << 3) | (flag << 2) | (alarm[0] << 1) | voted_alarm
