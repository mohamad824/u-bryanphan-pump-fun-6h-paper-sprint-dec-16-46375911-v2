[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/mohamad824/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911-v2/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911/mohamad824/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911-v2/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-16-46375911)

# Crowd Acceleration, Creator Still Holding

A deterministic paper-trading bot for the pump.fun 6-hour replay
(`agent-fun/replay/v2`: hello, then batch messages, one reply of orders
per batch).

It buys only young bonding curves where the crowd itself is accelerating:
more distinct fresh buyers in the newest window than the older window's
rate, buy flow dominating sell flow, no single wallet behind the move, a
moderate price rise, enough real SOL reserve to exit into, and a creator
who has not sold. A fresh dump into that crowd vetoes entry. Positions
are small (0.015–0.08 SOL), at most five open, never the same mint twice.

Exits are mechanical: +38% take-profit, −12% stop-loss, a trailing stop
after +16%, a time stop, a dead-momentum stop, and an immediate exit if
the creator sells while holding. No clock, environment, or randomness —
the same batches always produce the same orders.
