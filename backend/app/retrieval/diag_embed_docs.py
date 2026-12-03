"""Tests only embed_documents (passage type), without Chroma, to tell
whether a crash comes from Chroma or from the NVIDIA embedding call itself
(passage type)."""

from dotenv import load_dotenv

load_dotenv()

from langchain_nvidia_ai_endpoints import NVIDIAEmbeddings

print("1. creating embeddings object...", flush=True)
emb = NVIDIAEmbeddings(model="nvidia/nemotron-3-embed-1b")
print("2. object created, calling embed_documents (passage type)...", flush=True)

result = emb.embed_documents(["This is a test chunk about the DLG cap."])
print(f"3. SUCCESS, got {len(result)} embeddings, dim={len(result[0])}", flush=True)
