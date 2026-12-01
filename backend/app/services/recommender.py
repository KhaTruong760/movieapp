import os
import pickle
from typing import Optional

import numpy as np
import pandas as pd

# The pickle files live in the backend/ folder, two levels above this file.
SERVICES_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(os.path.dirname(SERVICES_DIR))
movies_path = os.path.join(BACKEND_DIR, "movies_list.pkl")
similarity_path = os.path.join(BACKEND_DIR, "similarity.pkl")

# These start empty and are filled in by load_recommender_data(), which the
# app calls once at startup (see lifespan in app/main.py). Routers should read
# them as recommender.movies_df etc. so they always see the loaded values.
movies_df: Optional[pd.DataFrame] = None
similarity: Optional[np.ndarray] = None
movies_list = []


def load_recommender_data():
    global movies_df, similarity, movies_list

    try:
        print("Loading pickle files...")
        with open(movies_path, "rb") as f:
            loaded_movies = pickle.load(f)
        with open(similarity_path, "rb") as f:
            loaded_similarity = pickle.load(f)
    except FileNotFoundError as e:
        print(f"Error loading pickle files: {e}")
        return
    except Exception as e:
        print(f"Error loading pickle files: {e}")
        return

    if not isinstance(loaded_movies, pd.DataFrame):
        print("Error: movies_list.pkl should contain a pandas DataFrame")
    else:
        movies_df = loaded_movies
        movies_list = movies_df["title"].values
        print(f"Loaded {len(movies_df)} movies successfully")

    if not isinstance(loaded_similarity, np.ndarray):
        print("Error: similarity.pkl should contain a numpy array")
    else:
        similarity = loaded_similarity
        print(f"Similarity matrix shape: {similarity.shape}")


def unload_recommender_data():
    global movies_df, similarity, movies_list

    movies_df = None
    similarity = None
    movies_list = []
