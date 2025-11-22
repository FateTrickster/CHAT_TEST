import os
import json
import asyncio
from typing import List, Dict
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from dotenv import load_dotenv
from openai import AsyncOpenAI, OpenAIError

# Load environment variables
load_dotenv()

app = FastAPI()

# Global chat history for short-term memory (Limit 20)
CHAT_HISTORY: List[Dict[str, str]] = []
HISTORY_LIMIT = 20

# HTML Frontend
html = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AI Chat MVP</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 0; padding: 20px; background-color: #f4f4f9; }
        #chat-container { max-width: 800px; margin: 0 auto; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 0 10px rgba(0,0,0,0.1); }
        #messages { height: 400px; overflow-y: auto; border: 1px solid #ddd; padding: 10px; margin-bottom: 10px; border-radius: 4px; background: #fafafa; }
        .message { margin: 5px 0; padding: 5px 10px; border-radius: 4px; word-wrap: break-word; }
        .message.user { background-color: #e3f2fd; text-align: right; margin-left: 20%; }
        .message.ai { background-color: #e8f5e9; text-align: left; margin-right: 20%; }
        .message.system { background-color: #eee; text-align: center; font-style: italic; font-size: 0.8em; }
        .meta { font-size: 0.8em; color: #888; margin-bottom: 2px; }
        #input-area { display: flex; gap: 10px; }
        input[type="text"] { flex: 1; padding: 10px; border: 1px solid #ddd; border-radius: 4px; }
        button { padding: 10px 20px; background-color: #007bff; color: white; border: none; border-radius: 4px; cursor: pointer; }
        button:hover { background-color: #0056b3; }
    </style>
</head>
<body>
    <div id="chat-container">
        <h2>AI Group Chat</h2>
        <div id="messages"></div>
        <div id="input-area">
            <input type="text" id="messageInput" placeholder="Type a message..." autocomplete="off"/>
            <button onclick="sendMessage()">Send</button>
        </div>
    </div>

    <script>
        let ws;
        let username = "";

        function init() {
            username = window.prompt("Enter your nickname:", "User_" + Math.floor(Math.random() * 1000));
            if (!username) username = "Anonymous_" + Math.floor(Math.random() * 1000);

            // Determine WebSocket URL
            const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            const wsUrl = `${protocol}//${window.location.host}/ws`;

            ws = new WebSocket(wsUrl);

            ws.onopen = () => {
                appendMessage("System", "Connected to chat server.", "system");
            };

            ws.onmessage = (event) => {
                const data = JSON.parse(event.data);
                appendMessage(data.sender, data.content, data.type);
            };

            ws.onclose = () => {
                appendMessage("System", "Disconnected from server.", "system");
            };

            document.getElementById("messageInput").addEventListener("keypress", function(event) {
                if (event.key === "Enter") {
                    sendMessage();
                }
            });
        }

        function sendMessage() {
            const input = document.getElementById("messageInput");
            const message = input.value.trim();
            if (message && ws) {
                const payload = {
                    sender: username,
                    content: message
                };
                ws.send(JSON.stringify(payload));
                input.value = "";
            }
        }

        function appendMessage(sender, content, type) {
            const messagesDiv = document.getElementById("messages");
            const messageDiv = document.createElement("div");
            messageDiv.classList.add("message");

            if (type === "human") {
                messageDiv.classList.add("user");
                // Simple check: if sender is me, maybe different style?
                // For now, all humans are "user" style (right aligned in CSS is usually for 'me', but here for all 'humans' vs 'ai')
                // Let's keep it simple: Humans (Blue), AI (Green).
            } else if (type === "ai") {
                messageDiv.classList.add("ai");
            } else {
                messageDiv.classList.add("system");
            }

            const metaDiv = document.createElement("div");
            metaDiv.classList.add("meta");
            metaDiv.innerText = sender;

            const textDiv = document.createElement("div");
            textDiv.innerText = content;

            if (type !== "system") {
                messageDiv.appendChild(metaDiv);
            }
            messageDiv.appendChild(textDiv);

            messagesDiv.appendChild(messageDiv);
            messagesDiv.scrollTop = messagesDiv.scrollHeight;
        }

        window.onload = init;
    </script>
</body>
</html>
"""

class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        # We broadcast JSON string
        message_str = json.dumps(message)
        for connection in self.active_connections:
            try:
                await connection.send_text(message_str)
            except:
                pass # Handle potential disconnected clients

manager = ConnectionManager()

async def get_ai_response(user_message: str, history: List[Dict[str, str]]) -> str:
    """
    Generates an AI response using OpenAI API or falls back to simulation.
    """
    api_key = os.environ.get("OPENAI_API_KEY")

    # Fallback if no key
    if not api_key:
        await asyncio.sleep(1) # Simulate latency
        return f"🤖 [Simulation] I received your message: '{user_message}'. (Set OPENAI_API_KEY to talk to real AI)"

    try:
        client = AsyncOpenAI(api_key=api_key)

        # Construct messages for context
        messages = [{"role": "system", "content": "You are a helpful AI assistant in a group chat. Be concise."}]

        # Add history context
        for msg in history:
            # Assuming history format: {'sender': 'Name', 'content': 'Msg'}
            role = "assistant" if msg.get("type") == "ai" else "user"
            messages.append({"role": role, "content": f"{msg['sender']}: {msg['content']}"})

        # Add current message (handled by history usually, but ensure it's in)
        # In our logic, we append to history BEFORE calling this, so history includes the latest trigger message.

        response = await client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=messages,
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"AI Error: {e}")
        return f"🤖 [Error] I couldn't connect to my brain. ({str(e)})"

@app.get("/")
async def get():
    return HTMLResponse(html)

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                msg_data = json.loads(data)
                sender = msg_data.get("sender", "Anonymous")
                content = msg_data.get("content", "")

                if not content:
                    continue

                # 1. Store in History
                chat_msg = {"sender": sender, "content": content, "type": "human"}
                CHAT_HISTORY.append(chat_msg)
                if len(CHAT_HISTORY) > HISTORY_LIMIT:
                    CHAT_HISTORY.pop(0)

                # 2. Broadcast User Message
                await manager.broadcast(chat_msg)

                # 3. Check for AI Trigger
                if "@AI" in content or "@ai" in content:
                    # Prepare and launch AI task
                    # We pass a copy of history to avoid modification during async wait
                    history_copy = list(CHAT_HISTORY)
                    asyncio.create_task(handle_ai_response(content, history_copy))

            except json.JSONDecodeError:
                pass

    except WebSocketDisconnect:
        manager.disconnect(websocket)
        # Optional: Broadcast disconnect message
        # await manager.broadcast({"sender": "System", "content": "A user disconnected", "type": "system"})

async def handle_ai_response(user_content: str, history: List[Dict[str, str]]):
    # Generate Response
    ai_reply_text = await get_ai_response(user_content, history)

    # Store AI response in history
    ai_msg = {"sender": "AI_Agent", "content": ai_reply_text, "type": "ai"}
    CHAT_HISTORY.append(ai_msg)
    if len(CHAT_HISTORY) > HISTORY_LIMIT:
        CHAT_HISTORY.pop(0)

    # Broadcast AI response
    await manager.broadcast(ai_msg)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
