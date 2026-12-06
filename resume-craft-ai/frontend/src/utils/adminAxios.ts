import axios from 'axios'

const API_BASE = '/api/v1'

const adminAxios = axios.create({
  baseURL: API_BASE,
})

adminAxios.interceptors.request.use((config) => {
  const token = localStorage.getItem('admin_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

export default adminAxios