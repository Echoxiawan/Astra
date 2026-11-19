/**
 * WebSocket 管理工具
 * 支持自动重连、心跳保持
 */

class WebSocketManager {
    constructor(url) {
        this.url = url
        this.ws = null
        this.reconnectTimer = null
        this.heartbeatTimer = null
        this.listeners = {}
        this.reconnectAttempts = 0
        this.maxReconnectAttempts = 10
        this.reconnectDelay = 3000
        this.isManualClose = false
    }

    connect() {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            return
        }

        try {
            this.ws = new WebSocket(this.url)

            this.ws.onopen = () => {
                console.log(`WebSocket connected: ${this.url}`)
                this.reconnectAttempts = 0
                this.startHeartbeat()
                this.emit('connected')
            }

            this.ws.onmessage = (event) => {
                try {
                    const data = JSON.parse(event.data)
                    this.emit('message', data)

                    // 根据消息类型分发
                    if (data.type) {
                        this.emit(data.type, data)
                    }
                } catch (e) {
                    console.error('WebSocket message parse error:', e)
                }
            }

            this.ws.onerror = (error) => {
                console.error('WebSocket error:', error)
                this.emit('error', error)
            }

            this.ws.onclose = () => {
                console.log('WebSocket closed')
                this.stopHeartbeat()
                this.emit('disconnected')

                if (!this.isManualClose) {
                    this.reconnect()
                }
            }
        } catch (e) {
            console.error('WebSocket connection failed:', e)
            this.reconnect()
        }
    }

    reconnect() {
        if (this.reconnectAttempts >= this.maxReconnectAttempts) {
            console.error('WebSocket max reconnect attempts reached')
            return
        }

        this.reconnectAttempts++
        const delay = this.reconnectDelay * Math.min(this.reconnectAttempts, 5)

        console.log(`WebSocket reconnecting in ${delay}ms (attempt ${this.reconnectAttempts})`)

        this.reconnectTimer = setTimeout(() => {
            this.connect()
        }, delay)
    }

    startHeartbeat() {
        this.heartbeatTimer = setInterval(() => {
            if (this.ws && this.ws.readyState === WebSocket.OPEN) {
                this.ws.send('ping')
            }
        }, 30000) // 30秒心跳
    }

    stopHeartbeat() {
        if (this.heartbeatTimer) {
            clearInterval(this.heartbeatTimer)
            this.heartbeatTimer = null
        }
    }

    on(event, callback) {
        if (!this.listeners[event]) {
            this.listeners[event] = []
        }
        this.listeners[event].push(callback)
    }

    off(event, callback) {
        if (!this.listeners[event]) return
        this.listeners[event] = this.listeners[event].filter(cb => cb !== callback)
    }

    emit(event, data) {
        if (!this.listeners[event]) return
        this.listeners[event].forEach(callback => {
            try {
                callback(data)
            } catch (e) {
                console.error(`WebSocket event handler error (${event}):`, e)
            }
        })
    }

    send(data) {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(typeof data === 'string' ? data : JSON.stringify(data))
        } else {
            console.warn('WebSocket is not connected')
        }
    }

    close() {
        this.isManualClose = true
        if (this.reconnectTimer) {
            clearTimeout(this.reconnectTimer)
        }
        this.stopHeartbeat()
        if (this.ws) {
            this.ws.close()
            this.ws = null
        }
    }
}

// 创建全局实例
const wsBaseUrl = process.env.VUE_APP_WS_BASE_URL || `ws://${window.location.host}`

// 设备状态 WebSocket（DeviceList 使用内联实现，此处仅保留 Manager 供导出）
export const devicesWS = new WebSocketManager(`${wsBaseUrl}/ws/devices`)

export default WebSocketManager
