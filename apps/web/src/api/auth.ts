import { post, get } from './client'
import type { LoginRequest, TokenResponse, User } from '@/types/media'

export function login(data: LoginRequest): Promise<TokenResponse> {
  return post<TokenResponse>('/auth/login', data)
}

export function getMe(): Promise<User> {
  return get<User>('/auth/me')
}

export function register(data: LoginRequest): Promise<User> {
  return post<User>('/auth/register', data)
}
