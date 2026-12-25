import { getCookie } from './csrftoken.js'

// The page defines basePath as the path that Nautobot is served under, such as "/nautobot".
const prefix = basePath.replace(/^\/+|\/+$/g, '')
const root = prefix ? `/${prefix}/api/` : '/api/'

// Collect the messages of a REST API error, which can be nested.
function messages(value, field = '') {
    if (Array.isArray(value)) return value.flatMap((item) => messages(item, field))
    if (value && typeof value === 'object')
        return Object.entries(value).flatMap(([key, item]) =>
            messages(item, ['detail', '__all__', 'non_field_errors'].includes(key) ? '' : key)
        )
    return [field ? `${field}: ${value}` : String(value)]
}

async function request(path, options = {}) {
    const response = await fetch(root + path, {
        credentials: 'same-origin',
        ...options,
        headers: { Accept: 'application/json', ...options.headers }
    })
    if (response.ok) return response

    const text = await response.text()
    let message = `${response.status} ${response.statusText}`
    try {
        message = messages(JSON.parse(text)).join('\n') || message
    } catch {
        // The response is not JSON, so the status has to do.
    }
    throw new Error(message)
}

export const getText = async (path) =>
    (await request(path, { headers: { Accept: '*/*' } })).text()

export const getJson = async (path) => (await request(path)).json()

export const send = async (method, path, data) =>
    (
        await request(path, {
            method,
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCookie('csrftoken')
            },
            body: JSON.stringify(data)
        })
    ).json()
