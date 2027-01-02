import type { Socket } from 'socket.io-client'

// Tells an open document that the server saved it. Only the SPA connects a
// socket (`controllers.ts`). Without one nothing is announced, and a save still
// learns from the server that its copy is outdated.

type Watched = { doctype: string; name: string; onUpdate: (modified: string) => void }

const watched: Watched[] = []
let socket: Socket | undefined

function subscribe({ doctype, name }: Watched) {
	socket?.emit('doc_subscribe', doctype, name)
}

export function connectDocUpdates(connection: Socket) {
	socket = connection
	// a reconnect is a new session on the server, which has joined no room yet
	socket.on('connect', () => watched.forEach(subscribe))
	socket.on('doc_update', (update: { doctype: string; name: string; modified: string }) => {
		for (const doc of watched) {
			if (doc.doctype === update.doctype && doc.name === String(update.name)) {
				doc.onUpdate(update.modified)
			}
		}
	})
}

export function watchDocUpdates(
	doctype: string,
	name: string,
	onUpdate: (modified: string) => void,
) {
	const doc = { doctype, name, onUpdate }
	watched.push(doc)
	// before that, the `connect` listener subscribes it
	if (socket?.connected) subscribe(doc)
}
