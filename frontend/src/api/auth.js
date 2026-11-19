import request from './index'
import JSEncrypt from 'jsencrypt'

// 获取 RSA 公钥
export function getPublicKey() {
    return request.get('/auth/public-key')
}

// 登录（支持密码加密传输）
export function login(data) {
    return request.post('/auth/login', data)
}

// 加密登录（密码必须加密传输）
export async function loginWithEncrypt(username, password) {
    // 1. 获取公钥
    const keyRes = await getPublicKey()
    const publicKeyPem = keyRes.public_key

    // 2. 使用 jsencrypt 加密密码（兼容 HTTP 和 HTTPS）
    const encryptedPassword = encryptPassword(publicKeyPem, password)
    if (!encryptedPassword) {
        throw new Error('密码加密失败，请重试')
    }

    // 3. 发送加密后的登录请求
    return request.post('/auth/login', {
        username,
        password: encryptedPassword
    })
}

// 使用 jsencrypt 进行 RSA 加密（兼容 HTTP 环境）
function encryptPassword(publicKeyPem, password) {
    const encryptor = new JSEncrypt()
    encryptor.setPublicKey(publicKeyPem)
    return encryptor.encrypt(password)
}

// 登出
export function logout() {
    return request.post('/auth/logout')
}

// 获取当前用户信息
export function getCurrentUser() {
    return request.get('/auth/me')
}

// 获取操作日志
export function getOperationLogs(params) {
    return request.get('/auth/logs', { params })
}
