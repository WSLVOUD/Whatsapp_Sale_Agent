import requests

url = "http://127.0.0.1:9380/api/v1/agents_openai/b4e8c228064811f1828572ce1591be44/chat/completions"

headers = {
    "Content-Type": "application/json",
    "Authorization": "Bearer ragflow-aBGIRcQGBTqICeY5UO4fcjfGcjOYMx5ESHwkU88JBTY"
}

data = {
    "model": "model",
    "messages": [
        {
            "role": "user",
            "content": "介绍你自己"
        }
    ],
    "stream": False
}

response = requests.post(url, headers=headers, json=data)
data_dict = response.json()

print(data_dict["choices"][0]["message"]["content"])
