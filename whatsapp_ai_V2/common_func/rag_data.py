import os

import requests  # 记得导入 requests 库，原代码里漏了
from config.settings import load_settings

def query_rag(query: str, document_id: str, threshold=0.2):
    _rag = load_settings().rag
    url = _rag.retrieval_url
    token = _rag.api_token
    if not token:
        raise RuntimeError("RAGFLOW_API_TOKEN is required; no default credential is allowed")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}"
    }

    # 设置请求体数据
    data = {
        "question": query,
        "dataset_ids": ["c2fc7bf617c811f1ad650242ac180006"],
        "document_ids": [document_id],
        "similarity_threshold": threshold,
        "top_k": 10,
        "rerank_id": "BAAI/bge-reranker-v2-m3"
    }
    
    # 发送POST请求
    try:
        response = requests.post(url, headers=headers, json=data)
        
        # 尝试解析JSON响应
        if response.status_code == 200:
            result = response.json()  
            list_contents = []
            
            # 遍历并筛选：只保留similarity ≥ threshold的内容
            for chunk in result['data']['chunks']:
                # 获取当前chunk的相似度值（确保是数字类型）
                chunk_similarity = float(chunk.get('similarity', 0))
                # 筛选判断
                if chunk_similarity >= threshold:
                    # 存储相似度和内容，方便后续排序
                    list_contents.append({
                        "similarity": chunk_similarity,
                        "content": chunk['content']
                    })
            
            # 核心修改1：按相似度降序排序（确保最高相似度在前）
            list_contents.sort(key=lambda x: x['similarity'], reverse=True)
            
            # 核心修改2：裁剪结果，只保留前6条
            top6_contents = list_contents[:6]
            
            # 提取纯文本内容返回（保持原有返回格式）
            final_contents = [item['content'] for item in top6_contents]

            return {
                "status": "success",
                "data": final_contents
            }
        else:
            return {
                "status": "failed",
                "response": f"请求服务器失败，状态码：{response.status_code}，响应内容：{response.text}"
            }
    except requests.exceptions.RequestException as e:
        print(f"请求异常: {e}")
        return {
            "status": "failed",
            "response": f"请求异常：{str(e)}"
        }

