import { reloadWithDevice } from './address.js'
import { getJson, send } from './api.js'

const field = (name) => document.getElementById(`id_${name}`)
// Fields are missing if the user has no permission for what they do.
const value = (name) => field(name)?.value.trim() ?? ''

/** Select an option of one of Nautobot's searchable dropdowns, or clear it. */
function select(name, id, label) {
    const element = field(name)
    if (!element) return
    if (id) element.replaceChildren(new Option(label, id, true, true))
    else element.value = ''
    element.dispatchEvent(new Event('change', { bubbles: true }))
}

/** Only offer interfaces once their device is known, and forget them when it changes. */
function dependOn(name, parent) {
    if (!field(name) || !field(parent)) return
    field(name).disabled = true
    // Dropdowns report changes with jQuery events, which plain listeners do not receive.
    window.jQuery(field(parent)).on('change', () => {
        select(name)
        field(name).disabled = !value(parent)
    })
}

function createDevice() {
    const device = {
        name: value('new_name'),
        device_type: value('new_device_type'),
        role: value('new_role'),
        location: value('new_location'),
        status: value('new_status')
    }
    if (Object.values(device).includes(''))
        throw new Error('Enter a name and choose a device type, role, location and status.')
    return send('POST', 'dcim/devices/', device)
}

async function findInterface(device, name) {
    const parameters = new URLSearchParams({ device, name })
    const { results } = await getJson(`dcim/interfaces/?${parameters}`)
    if (!results.length) throw new Error(`The new device has no interface ${name}.`)
    return results[0].id
}

const createCable = (a, b) =>
    send('POST', 'dcim/cables/', {
        termination_a_type: 'dcim.interface',
        termination_a_id: a,
        termination_b_type: 'dcim.interface',
        termination_b_id: b,
        status: { name: 'Connected' }
    })

/** Create what the user has asked for and return the id of the device. */
async function save() {
    const isNew = document.getElementById('topology-pane-new')?.classList.contains('active')
    const port = value(isNew ? 'new_interface' : 'add_interface')
    const remotePort = value('link_interface')
    if (!isNew && !value('add_device')) throw new Error('Choose a device.')
    if (Boolean(port) !== Boolean(remotePort))
        throw new Error('To create a cable, choose an interface on both devices.')

    if (!isNew) {
        if (port) await createCable(port, remotePort)
        return { id: value('add_device'), cabled: Boolean(port) }
    }

    const portName = field('new_interface')?.selectedOptions[0]?.text
    const device = await createDevice()
    if (port) {
        try {
            await createCable(await findInterface(device.id, portName), remotePort)
        } catch (error) {
            // Continue with the device that now exists, so that trying again does not create another.
            select('add_device', device.id, device.name)
            window.bootstrap.Tab.getOrCreateInstance('#topology-tab-existing').show()
            throw new Error(`${device.name} was created, but not its cable.\n${error.message}`)
        }
    }
    return { id: device.id, cabled: Boolean(port) }
}

export function setUpAddDevice(topology) {
    const modal = document.getElementById('topologyAddDeviceModal')
    if (!modal) return
    const alert = document.getElementById('topology-add-alert')
    const button = document.getElementById('topology-add-submit')

    const showError = (message) => {
        alert.textContent = message
        alert.classList.toggle('d-none', !message)
        if (message) alert.scrollIntoView({ block: 'nearest' })
    }

    dependOn('add_interface', 'add_device')
    dependOn('new_interface', 'new_device_type')
    dependOn('link_interface', 'link_device')

    modal.addEventListener('show.bs.modal', () => {
        showError('')
        // Offer to connect to the device that is selected on the diagram.
        const [node, ...others] = topology.selectedNodes()
        const [type, id] = node?.id.split(':') ?? []
        if (type === 'dcim.device' && !others.length) select('link_device', id, node.name)
    })

    document.getElementById('topology-add-form').addEventListener('submit', async (event) => {
        event.preventDefault()
        showError('')
        button.disabled = true
        try {
            const { id, cabled } = await save()
            reloadWithDevice(id, topology.positions(), cabled)
        } catch (error) {
            showError(error.message)
            button.disabled = false
        }
    })
}
