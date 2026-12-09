from api.db import LOCAL, initialize, seed, transaction

if __name__ == "__main__":
    if LOCAL:
        initialize()
    else:
        with transaction() as db:
            seed(db)
