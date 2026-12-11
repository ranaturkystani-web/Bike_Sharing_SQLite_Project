# Scheduler Update Smoke Checks — 11 December 2026

The full-pipeline scheduler now measures the interval start-to-start. The command below performs one immediate run plus 24 hourly intervals:

```bash
python run_pipeline.py --collect --interval-minutes 60 --runs 25
```

Keep the process running in a terminal. This is not a background service. Docker Compose performs one collection at startup and does not launch the repeating schedule.

Three timing checks passed: remaining wait before the deadline, zero wait at the deadline, and zero wait after a run overruns the interval. Python syntax compilation also passed for the updated runner, collector and dashboard. The separately documented automated suite remains 50/50 in `docs/test_results.txt`.
