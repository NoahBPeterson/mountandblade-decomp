# 028: File > Go/stop (or Single step) freezes the game for good; the frame limiter busy-waits

Status (2026-12-06): done. 32-bit: patches/play frame_limiter (0a7bbee4). Native: the limiter sleeps and leaves the wait on a stopped timer (697de982).

Found 2026-12-06 while profiling: the game hung at 100% CPU. For 60+ s, every sample was in
`CD3DApplication::Render3DEnvironment` + `DXUtil_Timer`.

## Cause (original behaviour)
- M&B added a frame limiter to the SDK's `Render3DEnvironment` (d3dapp.cpp):
  `while (fElapsedAppTime < m_fMinFrameTime) fElapsedAppTime += DXUtil_Timer(TIMER_GETELAPSEDTIME);`
- The menu's **Go/stop** (`IDM_TOGGLESTART`) and **Single step** (`IDM_SINGLESTEP`) clear `m_bFrameMoving` and call
  `DXUtil_Timer(TIMER_STOP)`.
- A stopped timer returns 0 elapsed time from then on. The SDK's early-out (`0 == elapsed && m_bFrameMoving`) no longer applies,
  so the loop never ends. The message loop never runs again, and the window can't even be closed.
- Even when it works, the limiter spins one core flat out between frames: in 30 s of normal play at the 120 fps cap,
  ~29% of samples were in the wait (Render3DEnvironment 19% + DXUtil_Timer 10% self).

## Fix (patches/play, replaces `CD3DApplication::Render3DEnvironment`)
- Leave the wait when the timer is stopped (`!m_bFrameMoving`).
- Sleep instead of spinning: `timeBeginPeriod(1)` once, then `Sleep(ms - 1)` for most of the remaining time, and spin only the last
  ~1 ms. Same frame pacing, a core freed (less heat and battery on laptops; under Wine it also gives the wineserver CPU back).
- Optionally hide the menu bar in the play build (ticket 027).

Port: same change in the portable build (SDL_DelayPrecise). Effort: S.
