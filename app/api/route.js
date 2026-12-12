import {env} from 'cloudflare:workers'
import {handle} from '../../lib/api.mjs'
export async function POST(req){ return handle(req,env.DB) }
