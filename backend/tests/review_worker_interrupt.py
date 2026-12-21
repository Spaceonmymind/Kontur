"""Run a real RQ worker and terminate its work horse at the chosen workflow boundary."""

import os
import signal
import sys
from pathlib import Path

from redis import Redis
from rq import Queue, Worker
from rq.serializers import JSONSerializer

from kontur import workflow_jobs
from kontur.config import load_settings

boundary, marker, *options = sys.argv[1:]
target = options[0] if options else ("A-13" if boundary == "before" else "A-17")
burst = not options
target_run = options[1] if len(options) > 1 else None
original_transition = workflow_jobs.transition
original_execute = workflow_jobs.execute


def interrupt():
    path = Path(marker)
    temp = path.with_suffix(".pending")
    temp.write_text(boundary)
    temp.replace(path)
    os.kill(os.getpid(), signal.SIGKILL)


def transition(conn, run, name, state, **kwargs):
    if boundary == "before" and name == target and (not target_run or str(run) == target_run) and state == "SUCCEEDED":
        original_transition(conn, run, name, state, **kwargs)
        interrupt()
    return original_transition(conn, run, name, state, **kwargs)


def execute(run, name, generation):
    original_execute(run, name, generation)
    if boundary == "after" and name == target and (not target_run or str(run) == target_run):
        interrupt()


workflow_jobs.transition = transition
if boundary == "after":
    # RQ resolves the dotted function stored in the job in the forked work horse.
    workflow_jobs.execute = execute
redis = Redis.from_url(load_settings().redis_url.get_secret_value())
queue = Queue(workflow_jobs.QUEUE, connection=redis, serializer=JSONSerializer)
Worker([queue], connection=redis, serializer=JSONSerializer).work(burst=burst)
