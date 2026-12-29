import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins:[react()],
  build:{outDir:"dist",emptyOutDir:true},
  server:{port:5173,proxy:{
    "/login":"http://127.0.0.1:8000","/register":"http://127.0.0.1:8000",
    "/logout":"http://127.0.0.1:8000","/chat.html":"http://127.0.0.1:8000",
    "/premium_status":"http://127.0.0.1:8000","/forgot-password":"http://127.0.0.1:8000",
    "/reset-password":"http://127.0.0.1:8000","/socket.io":{target:"http://127.0.0.1:8000",ws:true}
  }}
});