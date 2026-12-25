// The address of the page holds the filters and layers of the topology.

const POSITIONS_KEY = 'nautobot_topology.positions'

/** Return the parameters that describe the topology. */
export function currentParameters() {
    // Embedded in the page of a location, the topology shows that location.
    if (typeof is_htmx !== 'undefined') {
        const [, location] = window.location.pathname.match(/\/locations\/([^/]+)/) ?? []
        return new URLSearchParams(
            location ? { location, show_cables: 'on', show_unconnected: 'on' } : {}
        )
    }
    return new URLSearchParams(window.location.search)
}

/** Reload the page with another device, and keep the nodes where they are now. */
export function reloadWithDevice(id, positions, showCables) {
    const parameters = currentParameters()
    if (!parameters.getAll('topology_include').includes(id))
        parameters.append('topology_include', id)
    if (showCables) parameters.set('show_cables', 'on')
    parameters.delete('draw_init')
    try {
        sessionStorage.setItem(POSITIONS_KEY, JSON.stringify(positions))
    } catch {
        // Without storage, the nodes are placed anew.
    }
    window.location.search = parameters
}

/** Return the positions from before `reloadWithDevice`, once. */
export function takePositions() {
    try {
        const positions = JSON.parse(sessionStorage.getItem(POSITIONS_KEY))
        sessionStorage.removeItem(POSITIONS_KEY)
        return positions ?? {}
    } catch {
        return {}
    }
}
