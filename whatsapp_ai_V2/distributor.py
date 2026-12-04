
import json
import os


# 配置文件路径（用于持久化记录）
COUNTER_FILE = "email_counter.json"

class EmailDistributor:
    """邮件分配器：基于轮询算法公平分配邮件"""
    
    def __init__(self, business_emails, config_file=COUNTER_FILE):
        self.business_emails = business_emails
        self.num_business = len(business_emails)
        self.config_file = config_file
        self.current_counter = self._load_counter()
    
    def _load_counter(self):
        """从文件加载计数器"""
        try:
            if os.path.exists(self.config_file):
                with open(self.config_file, 'r') as f:
                    data = json.load(f)
                    return data.get('counter', 1)
            return 1
        except Exception as e:
            print(f"加载计数器失败: {e}")
            return 1
    
    def _save_counter(self):
        """保存计数器到文件"""
        try:
            with open(self.config_file, 'w') as f:
                json.dump({'counter': self.current_counter}, f)
        except Exception as e:
            print(f"保存计数器失败: {e}")
    
    def get_next_business_email(self):
        """
        获取下一个业务员邮箱
        基于轮询算法，公平分配
        """
        # 计算当前应该分配给哪个业务员
        # 使用取模运算实现轮询
        business_index = (self.current_counter - 1) % self.num_business
        
        # 获取对应的业务员邮箱
        selected_email = self.business_emails[business_index]
        
        # 更新计数器
        self.current_counter += 1
        
        # 保存计数器
        self._save_counter()
        
        # 记录分配日志
        print(f"邮件分配: 计数器={self.current_counter-1} -> 业务员[{business_index}] {selected_email}")
        
        return selected_email
    
    def get_custom_distribution(self, weights=None):
        """
        根据权重分配（预留功能，用于后续调整）
        weights: 权重列表，例如 [2, 2, 1, 1, 1, 1] 表示前两个业务员分配更多
        """
        if weights is None:
            return self.get_next_business_email()
        
        # 实现基于权重的分配逻辑
        # 这里暂不实现，保持简单轮询
        return self.get_next_business_email()
    
    def reset_counter(self, value=1):
        """重置计数器（管理功能）"""
        self.current_counter = value
        self._save_counter()
        print(f"计数器已重置为: {value}")
    
    def get_stats(self):
        """获取分配统计信息"""
        return {
            'current_counter': self.current_counter,
            'business_emails': self.business_emails,
            'num_business': self.num_business,
            'next_business_index': (self.current_counter - 1) % self.num_business
        }
    
# 业务员邮箱列表
BUSINESS_EMAILS = [
    "flori.fan@isemc.com",
    "elian.zhu@isemc.com",
    "johnny@isemc.com",
    "ethan.dai@isemc.com",
    "elian.zhu@isemc.com"
]

# 全局分配器实例
email_distributor = EmailDistributor(BUSINESS_EMAILS)