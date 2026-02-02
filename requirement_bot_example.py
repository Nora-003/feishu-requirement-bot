#!/usr/bin/env python3
"""
飞书需求收集机器人 - 示例实现
这是一个简化的示例代码，展示核心逻辑实现
"""

import json
import redis
import asyncio
from datetime import datetime
from typing import Dict, Optional, List
from enum import Enum

# 会话状态枚举
class SessionStep(Enum):
    WELCOME = "welcome"           # 欢迎阶段
    MODULE = "module"             # 选择产品模块
    DESCRIPTION = "description"   # 详细描述
    VALUE = "value"               # 需求价值
    TIME = "time"                 # 期望时间
    CONFIRM = "confirm"           # 确认提交
    COMPLETE = "complete"         # 完成


class ProductModule(Enum):
    """产品模块定义"""
    AUTODRIVE = "智驾"
    SYSTEM = "系统"
    VEHICLE = "车辆本体功能"
    OPERATION = "运营管理平台"
    MINIAPP = "小程序"
    DATAPLATFORM = "数据平台"


class ConversationSession:
    """会话管理类"""
    
    def __init__(self, user_id: str, chat_id: str):
        self.user_id = user_id
        self.chat_id = chat_id
        self.session_id = f"{user_id}:{chat_id}"
        self.step = SessionStep.WELCOME
        self.data = {
            "initial_idea": "",      # 初始需求描述
            "module": "",            # 产品模块
            "description": "",       # 详细描述
            "value": "",             # 需求价值
            "due_date": "",          # 期望上线时间
            "conversation_log": []   # 对话记录
        }
        self.created_at = datetime.now()
        self.last_activity = datetime.now()
        self.requirement_id = None   # 需求编号
    
    def add_conversation_log(self, role: str, content: str):
        """添加对话记录"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.data["conversation_log"].append(f"[{timestamp}] {role}: {content}")
        self.last_activity = datetime.now()
    
    def update_step(self, step: SessionStep):
        """更新会话步骤"""
        self.step = step
        self.last_activity = datetime.now()
    
    def to_dict(self) -> Dict:
        """转换为字典格式"""
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "chat_id": self.chat_id,
            "step": self.step.value,
            "data": self.data,
            "created_at": self.created_at.isoformat(),
            "last_activity": self.last_activity.isoformat(),
            "requirement_id": self.requirement_id
        }
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'ConversationSession':
        """从字典创建会话"""
        session = cls(data["user_id"], data["chat_id"])
        session.session_id = data["session_id"]
        session.step = SessionStep(data["step"])
        session.data = data["data"]
        session.created_at = datetime.fromisoformat(data["created_at"])
        session.last_activity = datetime.fromisoformat(data["last_activity"])
        session.requirement_id = data.get("requirement_id")
        return session


class RequirementBot:
    """需求收集机器人核心类"""
    
    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self.session_timeout = 1800  # 30分钟超时
        
        # 回复模板
        self.templates = {
            "welcome": "👋 您好！我是产品需求收集助手，很高兴为您服务！\n\n我将引导您完成需求提交，整个过程大约需要3-5分钟。请放心，我会一步步引导您。\n\n首先，请用一句话简单描述您的需求或遇到的问题：",
            
            "module_options": "🔍 明白了！您提到\"{initial_idea}\"。为了更好地分类和处理，请告诉我这个需求属于哪个产品模块？\n\n请选择：\n1️⃣ 智驾 - 自动驾驶相关功能\n2️⃣ 系统 - 车辆操作系统\n3️⃣ 车辆本体功能 - 车辆硬件功能\n4️⃣ 运营管理平台 - 后台管理系统\n5️⃣ 小程序 - 用户端小程序\n6️⃣ 数据平台 - 数据分析平台\n\n回复数字或模块名称即可。",
            
            "detail_prompt": "✅ 已记录：产品模块 - {module}\n\n现在请您详细描述这个需求：\n1. 基于什么场景？（如：雨天高速路、城市拥堵路段等）\n2. 需要什么类型的车辆？（如：Robotaxi、Robobus、特定车型等）\n3. 要解决什么具体问题？\n\n请尽量详细描述，这有助于我们准确理解需求。",
            
            "value_prompt": "📝 已记录详细描述！\n\n接下来，请说明这个需求的价值：\n如果不做这个功能/优化，会对业务产生什么影响？\n（例如：影响安全性、降低运营效率、增加成本等）",
            
            "time_prompt": "💎 已记录需求价值！\n\n最后，请告诉我期望的上线时间：\n（可以回复具体日期，如\"2025-03-15\"，或相对时间，如\"Q2 2025\"）",
            
            "confirmation": "📋 **需求信息总结**\n\n✅ **产品模块**：{module}\n✅ **需求描述**：\n{description}\n✅ **需求价值**：\n{value}\n✅ **期望上线时间**：{due_date}\n\n请确认以上信息是否正确？\n回复\"确认提交\"或指出需要修改的部分。",
            
            "success": "🎉 提交成功！您的需求已记录到产品需求库。\n\n📊 **需求编号**：{req_id}\n⏰ **提交时间**：{submit_time}\n👤 **提交人**：{user_name}\n\n您的需求将进入评估流程，产品团队会在3个工作日内联系您进一步沟通。\n\n感谢您的反馈！如有其他需求，随时找我。",
            
            "invalid_module": "抱歉，我没有理解您选择的模块。请从以下选项中选择：\n1️⃣ 智驾 2️⃣ 系统 3️⃣ 车辆本体功能 4️⃣ 运营管理平台 5️⃣ 小程序 6️⃣ 数据平台",
            
            "invalid_date": "抱歉，日期格式不正确。请使用以下格式：\n- 具体日期：2025-03-15\n- 相对时间：Q2 2025\n- 月份：2025年6月",
            
            "timeout": "⏰ 对话已超时。如果您还有需求要提交，请重新@我或私聊我。",
            
            "cancel": "好的，已取消当前需求提交。如有需要，随时找我。"
        }
    
    def get_session(self, user_id: str, chat_id: str) -> Optional[ConversationSession]:
        """获取会话"""
        session_key = f"session:{user_id}:{chat_id}"
        session_data = self.redis.get(session_key)
        
        if not session_data:
            return None
        
        session_dict = json.loads(session_data)
        session = ConversationSession.from_dict(session_dict)
        
        # 检查会话是否超时
        if (datetime.now() - session.last_activity).seconds > self.session_timeout:
            self.redis.delete(session_key)
            return None
        
        return session
    
    def save_session(self, session: ConversationSession):
        """保存会话"""
        session_key = f"session:{session.user_id}:{session.chat_id}"
        session_data = json.dumps(session.to_dict())
        self.redis.setex(session_key, self.session_timeout, session_data)
    
    def delete_session(self, session: ConversationSession):
        """删除会话"""
        session_key = f"session:{session.user_id}:{session.chat_id}"
        self.redis.delete(session_key)
    
    def parse_module(self, user_input: str) -> Optional[str]:
        """解析用户选择的模块"""
        module_map = {
            "1": ProductModule.AUTODRIVE.value,
            "智驾": ProductModule.AUTODRIVE.value,
            "2": ProductModule.SYSTEM.value,
            "系统": ProductModule.SYSTEM.value,
            "3": ProductModule.VEHICLE.value,
            "车辆本体功能": ProductModule.VEHICLE.value,
            "4": ProductModule.OPERATION.value,
            "运营管理平台": ProductModule.OPERATION.value,
            "5": ProductModule.MINIAPP.value,
            "小程序": ProductModule.MINIAPP.value,
            "6": ProductModule.DATAPLATFORM.value,
            "数据平台": ProductModule.DATAPLATFORM.value,
        }
        
        return module_map.get(user_input.strip())
    
    def validate_date(self, date_str: str) -> bool:
        """验证日期格式"""
        try:
            # 尝试解析常见日期格式
            formats = ["%Y-%m-%d", "%Y年%m月", "%Y/%m/%d"]
            for fmt in formats:
                try:
                    datetime.strptime(date_str, fmt)
                    return True
                except ValueError:
                    continue
            
            # 检查季度格式
            if date_str.startswith("Q") and len(date_str) >= 4:
                quarter = int(date_str[1])
                year = int(date_str[3:])
                if 1 <= quarter <= 4 and year >= 2020:
                    return True
            
            return False
        except:
            return False
    
    def generate_requirement_id(self) -> str:
        """生成需求编号"""
        date_str = datetime.now().strftime("%Y%m%d")
        # 实际应用中应该使用序列号生成器
        sequence = 1  # 这里应该是从数据库获取的序列号
        return f"REQ-{date_str}-{sequence:03d}"
    
    async def handle_message(self, user_id: str, chat_id: str, message: str) -> str:
        """处理用户消息"""
        
        # 获取或创建会话
        session = self.get_session(user_id, chat_id)
        
        if not session:
            # 新会话
            if message.lower() in ["取消", "退出", "stop", "cancel"]:
                return self.templates["cancel"]
            
            session = ConversationSession(user_id, chat_id)
            session.add_conversation_log("用户", message)
            self.save_session(session)
            
            # 发送欢迎消息
            return self.templates["welcome"]
        
        # 记录用户消息
        session.add_conversation_log("用户", message)
        
        # 根据当前步骤处理
        response = ""
        
        if session.step == SessionStep.WELCOME:
            # 处理初始需求描述
            session.data["initial_idea"] = message
            session.update_step(SessionStep.MODULE)
            
            response = self.templates["module_options"].format(
                initial_idea=session.data["initial_idea"]
            )
        
        elif session.step == SessionStep.MODULE:
            # 处理模块选择
            module = self.parse_module(message)
            
            if not module:
                response = self.templates["invalid_module"]
            else:
                session.data["module"] = module
                session.update_step(SessionStep.DESCRIPTION)
                
                response = self.templates["detail_prompt"].format(
                    module=module
                )
        
        elif session.step == SessionStep.DESCRIPTION:
            # 处理详细描述
            session.data["description"] = message
            session.update_step(SessionStep.VALUE)
            
            response = self.templates["value_prompt"]
        
        elif session.step == SessionStep.VALUE:
            # 处理需求价值
            session.data["value"] = message
            session.update_step(SessionStep.TIME)
            
            response = self.templates["time_prompt"]
        
        elif session.step == SessionStep.TIME:
            # 处理期望时间
            if not self.validate_date(message):
                response = self.templates["invalid_date"]
            else:
                session.data["due_date"] = message
                session.update_step(SessionStep.CONFIRM)
                
                response = self.templates["confirmation"].format(
                    module=session.data["module"],
                    description=session.data["description"],
                    value=session.data["value"],
                    due_date=session.data["due_date"]
                )
        
        elif session.step == SessionStep.CONFIRM:
            # 处理确认
            if message.lower() == "确认提交":
                # 生成需求编号
                req_id = self.generate_requirement_id()
                session.requirement_id = req_id
                session.update_step(SessionStep.COMPLETE)
                
                # 保存到数据库（这里简化为保存到Redis）
                self._save_requirement(session)
                
                # 发送成功消息
                response = self.templates["success"].format(
                    req_id=req_id,
                    submit_time=datetime.now().strftime("%Y-%m-%d %H:%M"),
                    user_name="用户"  # 实际应该从飞书API获取用户名
                )
                
                # 清理会话
                self.delete_session(session)
                
                # 发送群聊通知（异步）
                asyncio.create_task(self._send_group_notification(session))
            else:
                # 用户修改信息，根据修改内容调整步骤
                # 这里简化处理，重新开始
                session.data = {
                    "initial_idea": session.data["initial_idea"],
                    "module": "",
                    "description": "",
                    "value": "",
                    "due_date": "",
                    "conversation_log": session.data["conversation_log"]
                }
                session.update_step(SessionStep.MODULE)
                
                response = self.templates["module_options"].format(
                    initial_idea=session.data["initial_idea"]
                )
        
        # 记录机器人回复
        if response:
            session.add_conversation_log("机器人", response)
            self.save_session(session)
        
        return response
    
    def _save_requirement(self, session: ConversationSession):
        """保存需求到持久化存储"""
        # 实际应用中应该保存到数据库
        requirement_data = {
            "requirement_id": session.requirement_id,
            "user_id": session.user_id,
            "submit_time": session.created_at.isoformat(),
            "module": session.data["module"],
            "description": session.data["description"],
            "value": session.data["value"],
            "due_date": session.data["due_date"],
            "status": "已提交",
            "conversation_log": session.data["conversation_log"]
        }
        
        # 保存到Redis（实际应该保存到数据库）
        req_key = f"requirement:{session.requirement_id}"
        self.redis.setex(req_key, 86400 * 30, json.dumps(requirement_data))  # 30天
    
    async def _send_group_notification(self, session: ConversationSession):
        """发送群聊通知"""
        # 实际应用中应该调用飞书API发送消息到指定群聊
        notification = f"""
📢 **新需求提交通知**

🎯 **需求编号**：{session.requirement_id}
👤 **提交人**：用户（ID: {session.user_id}）
🏷️ **产品模块**：{session.data["module"]}
📅 **期望上线时间**：{session.data["due_date"]}

📝 **需求概要**：
{session.data["description"][:100]}...

请相关产品经理及时跟进评估。
"""
        
        print(f"发送群聊通知：{notification}")
        # 实际调用飞书API：await feishu_api.send_group_message(group_id, notification)


# FastAPI 集成示例
from fastapi import FastAPI, Request, HTTPException
from pydantic import BaseModel

app = FastAPI(title="飞书需求收集机器人")

# 初始化Redis连接
redis_client = redis.Redis(host='localhost', port=6379, db=0)
bot = RequirementBot(redis_client)


class FeishuMessage(BaseModel):
    """飞书消息事件模型"""
    challenge: Optional[str] = None
    token: Optional[str] = None
    type: str
    event: Optional[Dict] = None


@app.post("/feishu/webhook")
async def feishu_webhook(request: Request):
    """飞书事件回调接口"""
    
    # 验证请求
    data = await request.json()
    feishu_event = FeishuMessage(**data)
    
    # 处理飞书挑战（验证回调URL）
    if feishu_event.type == "url_verification":
        return {"challenge": feishu_event.challenge}
    
    # 处理消息事件
    if feishu_event.type == "event_callback":
        event = feishu_event.event
        
        if event.get("type") == "message":
            # 提取消息信息
            message = event.get("message", {})
            sender = event.get("sender", {})
            
            user_id = sender.get("sender_id", {}).get("user_id")
            chat_id = message.get("chat_id")
            content = message.get("content", "")
            
            # 解析JSON格式的消息内容
            try:
                content_json = json.loads(content)
                text = content_json.get("text", "")
            except:
                text = content
            
            # 处理消息
            response = await bot.handle_message(user_id, chat_id, text)
            
            # 返回响应（实际应该调用飞书API回复消息）
            return {"message": "处理成功", "response": response}
    
    return {"message": "事件已接收"}


@app.get("/health")
async def health_check():
    """健康检查"""
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}


# 命令行测试
async def test_bot():
    """测试机器人功能"""
    
    # 模拟Redis
    import fakeredis
    fake_redis = fakeredis.FakeRedis()
    test_bot = RequirementBot(fake_redis)
    
    # 测试对话流程
    test_cases = [
        ("用户1", "chat1", "测试车辆在雨天识别不准"),
        ("用户1", "chat1", "1"),
        ("用户1", "chat1", "场景：雨天高速公路\n车辆：Robotaxi\n问题：毫米波雷达误报"),
        ("用户1", "chat1", "影响安全性和运营效率"),
        ("用户1", "chat1", "2025-06-30"),
        ("用户1", "chat1", "确认提交"),
    ]
    
    print("开始测试需求收集机器人...")
    print("=" * 50)
    
    for user_id, chat_id, message in test_cases:
        print(f"用户: {message}")
        response = await test_bot.handle_message(user_id, chat_id, message)
        print(f"机器人: {response[:100]}...")
        print("-" * 50)


if __name__ == "__main__":
    # 运行测试
    asyncio.run(test_bot())
    
    # 启动API服务（实际部署时使用）
    # import uvicorn
    # uvicorn.run(app, host="0.0.0.0", port=8000)
