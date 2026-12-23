import { setUpAddDevice } from './add-device.js'
import { currentParameters, takePositions } from './address.js'
import { getJson, send } from './api.js'
import { downloadImage, downloadXml } from './downloads.js'
import { HIERARCHICAL, ORGANIC, Topology } from './graph.js'

const element = (id) => document.getElementById(id)
const container = element('visgraph')

const topology = new Topology(container, async (id, position) => {
    if (!element('id_save_coords')?.checked) return
    topology.pin(id, position)
    try {
        await send('PATCH', 'plugins/topology/save-coords/save_coords/', {
            node_id: id,
            view: topology.data.view,
            ...position
        })
    } catch (error) {
        console.error(`Could not save the position of ${id}:`, error)
    }
})
// Available in the browser console.
window.topology = topology

if (topologyData) topology.load(topologyData, takePositions())

const onClick = (id, action) =>
    element(id)?.addEventListener('click', async (event) => {
        event.preventDefault()
        try {
            await action()
        } catch (error) {
            console.error(error)
            window.alert(error.message)
        }
    })

const layoutButtons = { [ORGANIC]: 'btnTopologyOrganic', [HIERARCHICAL]: 'btnTopologyHierarchy' }

function setLayout(layout) {
    topology.setLayout(layout)
    for (const [name, id] of Object.entries(layoutButtons)) {
        element(id).setAttribute('aria-pressed', name === layout)
        element(id).classList.toggle('active', name === layout)
    }
}

for (const [layout, id] of Object.entries(layoutButtons)) onClick(id, () => setLayout(layout))
element(layoutButtons[ORGANIC])?.classList.add('active')

onClick('btnTopologyZoomIn', () => topology.zoom(1.2))
onClick('btnTopologyZoomOut', () => topology.zoom(1 / 1.2))
onClick('btnTopologyFit', () => topology.fit())
onClick('btnTopologyRefresh', async () => {
    const data = await getJson(`plugins/topology/topology-data/?${currentParameters()}`)
    topology.load(data, topology.positions())
})
onClick('btnDownloadImage', () => downloadImage(container))
onClick('btnDownloadXml', downloadXml)

const search = element('topology-node-search')
const find = () => search.classList.toggle('is-invalid', !topology.find(search.value))
onClick('topology-node-search-btn', find)
search?.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter') return
    event.preventDefault()
    find()
})
search?.addEventListener('input', () => search.classList.remove('is-invalid'))

setUpAddDevice(topology)
