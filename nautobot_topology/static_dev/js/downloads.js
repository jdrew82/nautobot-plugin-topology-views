import { currentParameters } from './address.js'
import { getText } from './api.js'

function download(url, name) {
    const link = document.createElement('a')
    link.href = url
    link.download = name
    document.body.appendChild(link)
    link.click()
    link.remove()
}

export function downloadImage(container) {
    const canvas = container.querySelector('canvas')
    if (canvas) download(canvas.toDataURL('image/png'), 'topology.png')
}

export async function downloadXml() {
    const xml = await getText(`plugins/topology/xml-export/?${currentParameters()}`)
    const url = URL.createObjectURL(new Blob([xml], { type: 'application/xml' }))
    download(url, 'topology.xml')
    URL.revokeObjectURL(url)
}
