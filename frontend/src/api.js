async function request(path, options={}) {
  const response=await fetch(path,{
    credentials:"same-origin",...options,
    headers:{...(options.body?{"Content-Type":"application/json"}:{}),...(options.headers||{})}
  });
  let data={};try{data=await response.json();}catch{}
  if(!response.ok){const error=new Error(data.message||data.error||"Something went wrong. Please try again.");error.status=response.status;throw error;}
  return data;
}
export const api={
  login:(username,password)=>request("/login",{method:"POST",body:JSON.stringify({username,password})}),
  register:(firstname,lastname,email,password)=>request("/register",{method:"POST",body:JSON.stringify({firstname,lastname,email,password})}),
  logout:()=>request("/logout",{method:"POST"}),
  chat:(msg)=>request("/chat.html",{method:"POST",body:JSON.stringify({msg})}),
  status:()=>request("/premium_status"),
  forgotPassword:(email)=>request("/forgot-password",{method:"POST",body:JSON.stringify({email})}),
  resetPassword:(token,password)=>request("/reset-password",{method:"POST",body:JSON.stringify({token,password})})
};