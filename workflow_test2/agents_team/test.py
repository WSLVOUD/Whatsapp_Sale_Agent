from agents import Agent, OpenAIChatCompletionsModel, AsyncOpenAI, set_tracing_disabled, Runner
from agents.mcp import MCPServerStreamableHttp, MCPServerStreamableHttpParams
import asyncio
from dotenv import load_dotenv
import os

BASE_URL = os.getenv('OPENAI_API_BASE')
APIKEY = os.getenv('OPENAI_API_KEY')


set_tracing_disabled(disabled=True)

client = AsyncOpenAI(api_key=APIKEY, base_url=BASE_URL)
model = OpenAIChatCompletionsModel(model="deepseek-chat", openai_client=client)


# 1. 配置MCP服务器参数
mcp_params = MCPServerStreamableHttpParams(
    url=os.getenv("MCP_BASE_URL", ""),
    # 如果需要添加headers（比如认证），可以在这里添加
    # headers={"Authorization": "Bearer your-token"},
    # 超时设置（可选）
    # timeout_seconds=30,
    # connection_timeout_seconds=30,
)

# 2. 创建MCP服务器实例
mcp_server = MCPServerStreamableHttp(
    params=mcp_params,
    cache_tools_list=True,  # 缓存工具列表，提升性能
    name="MyMCPToolServer",  # 自定义服务器名称
    client_session_timeout_seconds=30,  # 会话超时时间
    max_retry_attempts=3,  # 失败重试次数
    retry_backoff_seconds_base=1.0,  # 重试退避时间
    use_structured_content=False,  # 根据您的MCP服务器配置决定
)

# 3. 创建Agent并连接MCP工具
agent = Agent(
    name="MCPAssistant",
    instructions='你是一个助手',
    model=model,
    mcp_servers=[mcp_server],  # 将MCP服务器作为工具添加到Agent
    # 可选：配置工具审批策略
    # require_approval="never",  # 或者 "always"
)

# 4. 使用示例
async def main():
    try:
        # 启动MCP服务器连接
        await mcp_server.connect()
        
        # 列出可用的工具（可选，用于调试）
        tools_list = await mcp_server.list_tools()
        print(f"可用的工具: {[tool.name for tool in tools_list]}")
        
        # 运行Agent
        result = await Runner.run(
            agent,
            "你能连接上MCP工具吗？不用调用，告诉我工具信息即可"  # 替换为您的实际问题
        )
        
        print(f"Agent响应: {result.final_output}")
        
    except Exception as e:
        print(f"发生错误: {e}")
    finally:
        # 使用 cleanup() 方法正确清理
        await mcp_server.cleanup()


# 运行示例
if __name__ == "__main__":
    asyncio.run(main())