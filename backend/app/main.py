from fastapi import FastAPI

app = FastAPI(title="Staywise API")

@app.get("/api/health")
def health():
    return {"status": "ok"}
