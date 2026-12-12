"use client"
import {useEffect} from "react"
export default function Home(){
 useEffect(()=>{if(!document.querySelector('#loader')){let s=document.createElement('script');s.type='module';s.id='loader';s.src='/studio.js';document.body.appendChild(s)}},[])
 return <main id="studio" />
}
