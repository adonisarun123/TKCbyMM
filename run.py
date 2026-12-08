"""Start Keyword Radar: python run.py"""
import os

import uvicorn

if __name__ == "__main__":
    # One process only: the scheduler runs inside the app, so extra workers would duplicate jobs.
    uvicorn.run("app.main:app", host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))
