"""流式调用封装（保持 agents SDK 事件结构）。"""


def run_streamed(agent, input_data):
    from agents import Runner
    return Runner.run_streamed(agent, input=input_data)
