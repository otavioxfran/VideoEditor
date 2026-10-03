import urllib.request
import json

def run_test():
    data = {
        "model": "qwen3.5-4b-abliterated",
        "messages": [
            {"role": "system", "content": "You are a JSON generator. Respond ONLY with raw JSON starting with '{'."},
            {"role": "user", "content": "Respond strictly with JSON containing actual_topic: 'Banco Master' and central_question: 'Como operava?'"}
        ],
        "temperature": 0.1,
        "max_tokens": 4096
    }
    req = urllib.request.Request(
        "http://localhost:1234/v1/chat/completions",
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            msg = res["choices"][0]["message"]
            print("CONTENT len:", len(msg.get("content", "")))
            print("CONTENT sample:", ascii(msg.get("content", "")[:200]))
            print("REASONING len:", len(msg.get("reasoning_content", "")))
            print("REASONING sample:", ascii(msg.get("reasoning_content", "")[:200]))
    except Exception as e:
        print("Error:", e)

if __name__ == "__main__":
    run_test()
