import asyncio
import json
from common_func.redis_client import init_redis_pool, close_redis_pool, get_redis

async def view_all_conversations():
    """查看所有会话列表"""
    client = await get_redis()
    
    # 1. 查找所有会话的key (session:*:messages)
    print("\n" + "="*60)
    print("📋 所有会话列表")
    print("="*60)
    
    # 使用SCAN查找所有会话key
    cursor = 0
    conversation_keys = []
    while True:
        cursor, keys = await client.scan(cursor, match="session:*:messages", count=100)
        conversation_keys.extend(keys)
        if cursor == 0:
            break
    
    if not conversation_keys:
        print("📭 没有任何会话数据")
        return
    
    print(f"找到 {len(conversation_keys)} 个会话:\n")
    
    for i, key in enumerate(conversation_keys, 1):
        # 提取conversation_id
        conversation_id = key.replace("session:", "").replace(":messages", "")
        
        # 获取消息数量
        msg_count = await client.zcard(key)
        
        # 获取最新消息的时间
        latest_msgs = await client.zrevrange(key, 0, 0, withscores=True)
        latest_time = latest_msgs[0][1] if latest_msgs else None
        
        # 获取最早的消息
        earliest_msgs = await client.zrange(key, 0, 0, withscores=True)
        earliest_time = earliest_msgs[0][1] if earliest_msgs else None
        
        print(f"[{i}] 会话ID: {conversation_id}")
        print(f"    消息数: {msg_count}")
        if latest_time:
            from datetime import datetime
            print(f"    最新消息: {datetime.fromtimestamp(latest_time).strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"    最早消息: {datetime.fromtimestamp(earliest_time).strftime('%Y-%m-%d %H:%M:%S')}")
        print("-"*40)

async def view_conversation_messages(conversation_id: str, limit: int = 20):
    """查看指定会话的所有消息（按时间正序）"""
    client = await get_redis()
    
    print("\n" + "="*60)
    print(f"💬 会话详情: {conversation_id}")
    print("="*60)
    
    session_list_key = f"session:{conversation_id}:messages"
    
    # 检查会话是否存在
    exists = await client.exists(session_list_key)
    if not exists:
        print(f"❌ 会话 {conversation_id} 不存在")
        return
    
    # 获取所有消息ID（按时间正序）
    msg_ids = await client.zrange(session_list_key, 0, -1)
    total_count = len(msg_ids)
    
    print(f"总消息数: {total_count}\n")
    
    # 如果消息太多，只显示最近的limit条
    if total_count > limit:
        msg_ids = msg_ids[-limit:]
        print(f"⚠️  消息过多，只显示最近的 {limit} 条\n")
    
    # 获取每条消息的内容
    for i, msg_id in enumerate(msg_ids, 1):
        message_key = f"message:{conversation_id}:{msg_id}"
        msg_json = await client.get(message_key)
        
        if msg_json:
            msg_data = json.loads(msg_json)
            
            # 格式化显示
            print(f"[{i}] {msg_data.get('time', '未知时间')}")
            print(f"    发送方: {msg_data.get('phone_number', '未知')}")
            print(f"    角色: {msg_data.get('role', '未知')}")
            print(f"    接收方: {msg_data.get('recipient', '未知')}")
            print(f"    内容: {msg_data.get('chat', '')}")
            
            # 显示消息ID
            print(f"    ID: {msg_data.get('id', '')}")
            print("-"*40)
        else:
            print(f"[{i}] 消息 {msg_id} 已过期")
            print("-"*40)

async def view_offline_queues():
    """查看所有离线消息队列"""
    client = await get_redis()
    
    print("\n" + "="*60)
    print("📦 离线消息队列")
    print("="*60)
    
    # 查找所有离线队列
    cursor = 0
    queue_keys = []
    while True:
        cursor, keys = await client.scan(cursor, match="offline_queue:*", count=100)
        queue_keys.extend(keys)
        if cursor == 0:
            break
    
    if not queue_keys:
        print("📭 没有离线消息")
        return
    
    for key in queue_keys:
        recipient = key.replace("offline_queue:", "")
        queue_length = await client.llen(key)
        
        print(f"\n📱 业务员: {recipient}")
        print(f"   离线消息数: {queue_length}")
        
        # 查看前3条消息预览
        if queue_length > 0:
            preview_msgs = await client.lrange(key, 0, 2)
            print(f"   消息预览:")
            for j, msg_json in enumerate(preview_msgs, 1):
                try:
                    msg = json.loads(msg_json)
                    print(f"      [{j}] 来自: {msg.get('phone_number')}, "
                          f"内容: {msg.get('chat', '')[:30]}...")
                except:
                    print(f"      [{j}] 解析失败")
            
            if queue_length > 3:
                print(f"      ... 还有 {queue_length - 3} 条消息")

async def view_redis_stats():
    """查看Redis统计信息（针对你的数据结构）"""
    client = await get_redis()
    
    print("\n" + "="*60)
    print("📊 Redis 聊天数据统计")
    print("="*60)
    
    # 1. 统计各类型key的数量
    print("\n📈 Key类型统计:")
    
    # 会话列表
    cursor = 0
    session_count = 0
    while True:
        cursor, keys = await client.scan(cursor, match="session:*:messages", count=1000)
        session_count += len(keys)
        if cursor == 0:
            break
    print(f"  会话索引 (session:*:messages): {session_count}")
    
    # 消息详情
    cursor = 0
    message_count = 0
    while True:
        cursor, keys = await client.scan(cursor, match="message:*", count=1000)
        message_count += len(keys)
        if cursor == 0:
            break
    print(f"  消息详情 (message:*): {message_count}")
    
    # 离线队列
    cursor = 0
    offline_count = 0
    while True:
        cursor, keys = await client.scan(cursor, match="offline_queue:*", count=1000)
        offline_count += len(keys)
        if cursor == 0:
            break
    print(f"  离线队列 (offline_queue:*): {offline_count}")
    
    # 2. 查看Redis服务器信息
    info = await client.info()
    print(f"\n💾 内存使用: {info.get('used_memory_human')}")
    print(f"📅 运行时间: {info.get('uptime_in_days')} 天")
    print(f"🔗 当前连接: {info.get('connected_clients')}")

async def search_messages(keyword: str, limit: int = 50):
    """搜索包含关键词的消息（在所有会话中）"""
    client = await get_redis()
    
    print("\n" + "="*60)
    print(f"🔍 搜索关键词: '{keyword}'")
    print("="*60)
    
    # 获取所有消息key
    cursor = 0
    message_keys = []
    while True:
        cursor, keys = await client.scan(cursor, match="message:*", count=1000)
        message_keys.extend(keys)
        if cursor == 0:
            break
    
    found = 0
    for key in message_keys:
        if found >= limit:
            break
            
        msg_json = await client.get(key)
        if msg_json:
            try:
                msg = json.loads(msg_json)
                chat_content = msg.get('chat', '')
                if keyword.lower() in chat_content.lower():
                    found += 1
                    print(f"\n[{found}] 会话: {msg.get('conversation_id')}")
                    print(f"    时间: {msg.get('time')}")
                    print(f"    发送方: {msg.get('phone_number')}")
                    print(f"    内容: {chat_content}")
                    print("-"*40)
            except:
                continue
    
    if found == 0:
        print("❌ 没有找到包含关键词的消息")


async def main():
    """主函数 - 交互式查看"""
    # 启动应用初始化连接池
    await init_redis_pool()
    
    try:
        
        # 1. 首先查看统计信息
        await view_redis_stats()
        
        # 2. 查看所有会话
        await view_all_conversations()
        
        # 3. 如果你想查看特定会话的详细消息（替换为实际的conversation_id）
        # await view_conversation_messages("your_conversation_id_here", limit=10)
        
        # 4. 查看离线队列
        await view_offline_queues()
        
        # 5. 搜索功能（可选）
        # await search_messages("你好", limit=20)
        
    except Exception as e:
        print(f"❌ 发生错误: {e}")
    finally:
        # 应用关闭时
        await close_redis_pool()

if __name__ == '__main__':
    asyncio.run(main())