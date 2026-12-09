import os

# Internal calls between agents are authenticated; tests use a throwaway token.
os.environ.setdefault("INTERNAL_API_TOKEN", "test-token-0123456789abcdef")
