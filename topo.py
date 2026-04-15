#!/usr/bin/env python3
from mininet.topo import Topo
from mininet.net import Mininet
from mininet.node import RemoteController, OVSSwitch
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel
from functools import partial

class CustomTopo( Topo ):
    def build(self):
        # 1. 定義交換機
        s1 = self.addSwitch('s1')
        s2 = self.addSwitch('s2')
        s3 = self.addSwitch('s3')
        s4 = self.addSwitch('s4')

        # 2. 定義主機 (合併 IP 與 Gateway 設定，不要寫兩次)
        # s2 底下
        '''
        h1 = self.addHost('h1', 
                  ip='10.0.1.1/24', 
                  mac='00:00:00:00:00:01', 
                  defaultRoute='via 10.0.1.254')
        h2 = self.addHost('h2', 
                          ip='10.0.1.2/24', 
                          mac='00:00:00:00:00:02', 
                          defaultRoute='via 10.0.1.254')
        '''
        h1 = self.addHost('h1', ip='10.0.1.1/24', defaultRoute='via 10.0.1.254')
        h2 = self.addHost('h2', ip='10.0.1.2/24', defaultRoute='via 10.0.1.254')
        # s3 底下
        h3 = self.addHost('h3', ip='10.0.3.1/24', defaultRoute='via 10.0.3.254')
        h4 = self.addHost('h4', ip='10.0.3.2/24', defaultRoute='via 10.0.3.254')
        # s4 底下
        h5 = self.addHost('h5', ip='10.0.5.1/24', defaultRoute='via 10.0.5.254')
        h6 = self.addHost('h6', ip='10.0.5.2/24', mac='00:00:00:00:00:06',defaultRoute='via 10.0.5.254')

        # 3. 建立連線: 主機到交換機
        self.addLink(h1, s2)
        self.addLink(h2, s2)
        self.addLink(h3, s3)
        self.addLink(h4, s3)
        self.addLink(h5, s4)
        self.addLink(h6, s4)

        # 4. 建立連線: 交換機到核心 s1
        self.addLink(s1, s2)
        self.addLink(s1, s3)
        self.addLink(s1, s4)

# 為了支援 sudo mn --custom topo.py --topo mytopo
topos = { 'mytopo': ( lambda: CustomTopo() ) }

if __name__ == '__main__':
    setLogLevel('info')
    topo = CustomTopo()
    
    # 強制指定所有交換機使用 OpenFlow 1.3
    switch_class = partial(OVSSwitch, protocols='OpenFlow13')
    
    c = RemoteController('c0', ip='127.0.0.1', port=6653)
    
    # 關鍵：autoSetMacs=True 會讓 h1 MAC 變回 00:00:00:00:00:01
    net = Mininet(topo=topo, 
                  controller=c, 
                  switch=switch_class, 
                  link=TCLink, 
                  autoSetMacs=True)
    
    net.start()
    CLI(net)
    net.stop()