from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from app.config import settings

# Base class used by SQLAlchemy database models to inherit table features
Base = declarative_base()

# Initialize the PostgreSQL engine with connection pooling to reuse active database connections
engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,  # Test if the connection is alive before trying to send queries
    pool_size=10,        # Maximum number of persistent connections to keep open
    max_overflow=20      # Extra connections allowed beyond pool_size during spike traffic
)

# Factory to generate database session connections for individual requests
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Helper function (FastAPI Dependency) that manages the lifecycle of a database connection session.
# It yields an active session to the endpoint and guarantees that the connection is closed when the request is done.
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

