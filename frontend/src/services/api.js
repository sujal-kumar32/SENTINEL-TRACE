import axios from "axios";
let csrfToken=null;

export function setCsrfToken(token){
 csrfToken=token||null;
}

export function getApiErrorMessage(error,fallback){
 const detail=error?.response?.data?.detail;
 if(typeof detail==="string"&&detail.trim())return detail;
 if(Array.isArray(detail)){
  const messages=detail.map(issue=>issue?.msg).filter(message=>typeof message==="string"&&message);
  if(messages.length)return messages.join(" ");
 }
 return typeof error?.message==="string"&&error.message?error.message:fallback;
}

const defaultApiUrl=new URL(window.location.origin);
defaultApiUrl.port="8000";
export const API_BASE_URL=import.meta.env.VITE_API_URL||defaultApiUrl.origin;

const api=axios.create({
 baseURL:API_BASE_URL,
 withCredentials:true
});

api.interceptors.request.use(config=>{
 if(csrfToken&&!["get","head","options"].includes((config.method||"get").toLowerCase())){
  config.headers.set("X-CSRF-Token",csrfToken);
 }
 return config;
});

api.interceptors.response.use(response=>response,error=>{
 const url=error.config?.url||"";
 const isAuthenticationRequest=/\/api\/auth\/(login|register-overseer|register-client|me)$/.test(url);
 if(error.response?.status===401&&!isAuthenticationRequest){
  setCsrfToken(null);
  window.dispatchEvent(new Event("sentinel-session-expired"));
 }
 return Promise.reject(error);
});

export default api;
