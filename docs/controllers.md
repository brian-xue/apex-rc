# Your own controller

Put a Python file into `var/controllers/` (or `controllers/` in `CAR_GAME_HOME`), restart the game, and choose it under Opponent, Custom. It drives the same car on the same course as every other ghost, before the race. The game runs your file with all the rights of your account: use only code you trust.

```python
# var/controllers/pursuit.py
import math
from types import SimpleNamespace


class Pursuit:
    def reset(self, reference, delta, accel):  # before the lap
        self.r, self.line = reference, reference.line

    def act(self, o):                          # every 50 ms
        ahead = 0.3 + 0.1 * o.v
        x, y = self.line.pose_at((o.s + ahead) % self.line.length)[:2]
        a = math.remainder(math.atan2(y - o.y, x - o.x) - o.yaw, 2 * math.pi)
        v = 0.8 * self.r.v_plan_at(o.s + 0.06 * o.v)
        return SimpleNamespace(steer=math.atan(0.66 * math.sin(a) / ahead), accel=self.r.a_plan_at(o.s) + 3.0 * (v - o.v))


def make(config):                              # the configuration of the research project
    return Pursuit()
```

`act` gets the research project's `Observation`: `t`, position along the line `s`, errors `e_y` and `e_psi`, planned speed `v_plan`, and the measured `x`, `y`, `delta`, `v`, `yaw`, `yaw_rate`, `beta` (sideslip). The friction of the road is not part of it.

`reference` holds the line (`length`, `pose_at(s)`) and the speed plan (`v_plan_at(s)`, `a_plan_at(s)`). `act` returns a wheel angle in radians and an acceleration in m/s². The game limits both to what the car can do.

A ghost is driven again when the file changes.

To build on the MPC of the research project, let `make` call `pilot.control.make_controller("slip-mpc", config)` and wrap what it returns. It then uses the [backend](backends.md) that the game was started with.

If your code raises an error or returns something that is not a number, the game says so and there is no ghost. It does not stop code that never returns: then close the game.
