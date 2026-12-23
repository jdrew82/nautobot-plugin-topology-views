import { DataSet } from 'vis-data/esnext'
import { Network } from 'vis-network/esnext'

export const ORGANIC = 'organic'
export const HIERARCHICAL = 'hierarchical'

// Give up on finding the best positions after this time, to show large topologies sooner.
const MAX_STABILIZATION_MS = 10000
const MIN_SCALE = 0.08
const MAX_SCALE = 5

const fontColor = () =>
    document.documentElement.dataset.nautobotColorMode === 'dark' ? '#fff' : '#000'

// vis-network only renders titles as HTML if they are elements. The server has escaped the values in them.
function htmlTitle(html) {
    const element = document.createElement('div')
    element.innerHTML = html
    return element
}

function networkOptions(layout, edges) {
    const hierarchical = layout === HIERARCHICAL
    return {
        interaction: {
            hover: true,
            hoverConnectedEdges: true,
            multiselect: true
        },
        layout: {
            hierarchical: hierarchical && {
                direction: 'UD',
                // Follow the arrows if every link has one, as in the power layer.
                sortMethod: edges.every((edge) => edge.arrows) ? 'directed' : 'hubsize',
                shakeTowards: 'leaves',
                levelSeparation: 180,
                nodeSpacing: 150,
                treeSpacing: 220
            }
        },
        nodes: {
            shape: 'image',
            brokenImage: brokenImage ?? '',
            size: 35,
            font: { multi: 'md', face: 'helvetica', color: fontColor() }
        },
        edges: {
            length: 100,
            width: 2,
            font: { face: 'helvetica' },
            shadow: { enabled: true }
        },
        physics: hierarchical ? false : { solver: 'forceAtlas2Based' }
    }
}

/** Draws a topology and keeps the data that it was drawn from. */
export class Topology {
    /** `onMove(id, position)` is called for each node that the user has moved in the organic layout. */
    constructor(container, onMove) {
        this.container = container
        this.onMove = onMove
        this.layout = ORGANIC
        this.data = { nodes: [], edges: [] }
        this.network = null

        new MutationObserver(() =>
            this.network?.setOptions({ nodes: { font: { color: fontColor() } } })
        ).observe(document.documentElement, {
            attributes: true,
            attributeFilter: ['data-nautobot-color-mode']
        })
    }

    /** Show other data. Nodes without a saved position are placed at `positions`, if it has them. */
    load(data, positions = {}) {
        this.data = data
        this.draw(positions)
    }

    setLayout(layout) {
        this.layout = layout
        this.draw()
    }

    draw(positions = {}) {
        clearTimeout(this.timer)
        this.network?.destroy()

        const hierarchical = this.layout === HIERARCHICAL
        this.nodes = new DataSet(
            this.data.nodes.map((node) => {
                const result = { ...node, title: htmlTitle(node.title) }
                if (hierarchical) {
                    delete result.x
                    delete result.y
                    delete result.physics
                } else if (node.physics && positions[node.id]) {
                    Object.assign(result, positions[node.id], { physics: false })
                }
                return result
            })
        )
        this.edges = new DataSet(
            this.data.edges.map((edge) => ({ ...edge, title: htmlTitle(edge.title) }))
        )
        this.network = new Network(
            this.container,
            { nodes: this.nodes, edges: this.edges },
            networkOptions(this.layout, this.data.edges)
        )
        this.network.on('dragEnd', (event) => this.moved(event.nodes))
        this.network.on('doubleClick', (event) => this.open(event))

        if (!hierarchical) {
            // Stop moving nodes once they have found their place.
            const freeze = () => {
                clearTimeout(this.timer)
                this.network.setOptions({ physics: false })
            }
            this.network.once('stabilizationIterationsDone', freeze)
            this.timer = setTimeout(freeze, MAX_STABILIZATION_MS)
        }
        this.network.fit()
    }

    moved(ids) {
        // Positions in the hierarchical layout make no sense in the organic one.
        if (this.layout === HIERARCHICAL) return
        for (const [id, position] of Object.entries(this.network.getPositions(ids)))
            this.onMove(id, position)
    }

    /** Keep a node where the user has put it when the topology is drawn again. */
    pin(id, position) {
        Object.assign(
            this.data.nodes.find((node) => node.id === id),
            position,
            { physics: false }
        )
    }

    open({ nodes, edges }) {
        const items = nodes.length ? this.nodes.get(nodes) : this.edges.get(edges)
        for (const { href } of items) if (href) window.open(href, '_blank')
    }

    /** Return the current positions, or none if the layout is only temporary. */
    positions() {
        return this.network && this.layout === ORGANIC ? this.network.getPositions() : {}
    }

    selectedNodes() {
        return this.network ? this.nodes.get(this.network.getSelectedNodes()) : []
    }

    /** Select the next node with the text in its name. Return whether there is one. */
    find(text) {
        const wanted = text.trim().toLowerCase()
        const matches = this.data.nodes.filter(({ name }) => name.toLowerCase().includes(wanted))
        if (!wanted || !matches.length) return false
        const [current] = this.network.getSelectedNodes()
        const { id } = matches[(matches.findIndex((node) => node.id === current) + 1) % matches.length]
        this.network.selectNodes([id])
        this.network.focus(id, { scale: 1.25, animation: true })
        return true
    }

    zoom(factor) {
        if (!this.network) return
        const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, this.network.getScale() * factor))
        this.network.moveTo({ scale, animation: true })
    }

    fit() {
        this.network?.fit({ animation: true })
    }
}
