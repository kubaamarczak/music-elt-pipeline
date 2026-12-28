"""
Pushes the local music_pipeline.duckdb to a private Hugging Face dataset
repo, so that dashboard.py can download it on Streamlit Cloud.

After each local pipeline run (extract.py -> load_to_duckdb.py -> dbt run
-> forecast.py), run:

    python upload_db_to_hf.py

Requirements:
    pip install huggingface_hub

Env vars (or .env, loaded via python-dotenv), both required:
    HF_TOKEN    = your Hugging Face access token (write access, https://huggingface.co/settings/tokens)
    HF_REPO_ID  = e.g. "your-name/music-pipeline-db"
"""

import os

from dotenv import load_dotenv
from huggingface_hub import HfApi

load_dotenv()

DB_FILENAME = "music_pipeline.duckdb"
DB_PATH = os.path.join(os.path.dirname(__file__), DB_FILENAME)

HF_TOKEN = os.environ["HF_TOKEN"]
HF_REPO_ID = os.environ["HF_REPO_ID"]

api = HfApi(token=HF_TOKEN)

# Creates the dataset repo as private on the first run, if it does not exist yet
api.create_repo(
    repo_id=HF_REPO_ID,
    repo_type="dataset",
    private=True,
    exist_ok=True,
)

api.upload_file(
    path_or_fileobj=DB_PATH,
    path_in_repo=DB_FILENAME,
    repo_id=HF_REPO_ID,
    repo_type="dataset",
)

print(f"Uploaded: {DB_FILENAME} -> {HF_REPO_ID}")
