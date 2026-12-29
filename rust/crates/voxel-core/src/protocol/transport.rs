use std::sync::mpsc::{self, Receiver, Sender};

use crate::packets::{ClientPacket, ServerPacket};

pub const PROTOCOL_VERSION: u32 = 2;

pub trait ClientTransport: Send {
    fn send(&self, packet: ClientPacket) -> bool;
    fn try_recv(&self) -> Option<ServerPacket>;
}

pub trait ServerTransport: Send {
    fn send(&self, packet: ServerPacket) -> bool;
    fn try_recv(&self) -> Option<ClientPacket>;
}

pub struct LocalClientTransport {
    tx: Sender<ClientPacket>,
    rx: Receiver<ServerPacket>,
}

impl ClientTransport for LocalClientTransport {
    fn send(&self, packet: ClientPacket) -> bool {
        self.tx.send(packet).is_ok()
    }

    fn try_recv(&self) -> Option<ServerPacket> {
        self.rx.try_recv().ok()
    }
}

pub struct LocalServerTransport {
    tx: Sender<ServerPacket>,
    rx: Receiver<ClientPacket>,
}

impl ServerTransport for LocalServerTransport {
    fn send(&self, packet: ServerPacket) -> bool {
        self.tx.send(packet).is_ok()
    }

    fn try_recv(&self) -> Option<ClientPacket> {
        self.rx.try_recv().ok()
    }
}

pub struct LocalTransport;

impl LocalTransport {
    pub fn pair() -> (LocalClientTransport, LocalServerTransport) {
        let (c2s_tx, c2s_rx) = mpsc::channel();
        let (s2c_tx, s2c_rx) = mpsc::channel();
        (
            LocalClientTransport {
                tx: c2s_tx,
                rx: s2c_rx,
            },
            LocalServerTransport {
                tx: s2c_tx,
                rx: c2s_rx,
            },
        )
    }
}
