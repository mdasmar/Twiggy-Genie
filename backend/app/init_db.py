from app.db import Base, engine
from app import models


def initialize_database() -> None:
    Base.metadata.create_all(bind=engine, checkfirst=True)


if __name__ == "__main__":
    initialize_database()
