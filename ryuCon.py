from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, DEAD_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, arp, ipv4, icmp
from ryu.lib import hub


class L3RoutingController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(L3RoutingController, self).__init__(*args, **kwargs)
        self.mac_to_port = {}
        self.datapaths = {}
        self.ip_to_mac = {}
        self.monitor_thread = hub.spawn(self._monitor)
        self.gateway_mac = '00:00:00:ff:ff:ff'

    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER, CONFIG_DISPATCHER])
    def _state_change_handler(self, ev):
        datapath = ev.datapath
        if ev.state == MAIN_DISPATCHER:
            self.datapaths[datapath.id] = datapath
            self.mac_to_port.setdefault(datapath.id, {})
            if datapath.id == 1:
                self.logger.info('[SWITCH CONNECTED] S1 (Core) is ready.')

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        ofp = datapath.ofproto
        parser = datapath.ofproto_parser

        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofp.OFPP_CONTROLLER, ofp.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions)

        if datapath.id == 1:
            match_drop = parser.OFPMatch(eth_src='00:00:00:00:00:06')
            self.add_flow(datapath, 200, match_drop, [], 'Task 2: Block h6 on S1')

            match_icmp = parser.OFPMatch(eth_type=0x0800, ip_proto=1)
            actions_icmp = [parser.OFPActionOutput(ofp.OFPP_CONTROLLER, ofp.OFPCML_NO_BUFFER)]
            self.add_flow(datapath, 150, match_icmp, actions_icmp, 'Debug ICMP on S1')

    def add_flow(self, datapath, priority, match, actions, msg=None):
        ofp = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(
            datapath=datapath,
            priority=priority,
            match=match,
            instructions=inst
        )
        datapath.send_msg(mod)
        if msg and datapath.id == 1:
            self.logger.info('[S1 FLOW INSTALLED] %s', msg)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        ofp = datapath.ofproto
        parser = datapath.ofproto_parser
        in_port = msg.match['in_port']

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        if not eth:
            return

        self.mac_to_port[datapath.id][eth.src] = in_port

        pkt_arp = pkt.get_protocol(arp.arp)
        pkt_ipv4 = pkt.get_protocol(ipv4.ipv4)
        pkt_icmp = pkt.get_protocol(icmp.icmp)

        if pkt_arp:
            self.ip_to_mac[pkt_arp.src_ip] = eth.src
            if pkt_arp.dst_ip.endswith('.254'):
                self._handle_arp_reply(datapath, in_port, eth.src, pkt_arp.dst_ip)
                return
            else:
                self._handle_flood(datapath, in_port, msg.data)
                return

        if pkt_ipv4:
            dst_ip = pkt_ipv4.dst
            src_ip = pkt_ipv4.src

            if datapath.id == 1:
                out_port = self._get_l3_out_port(dst_ip)
                if out_port:
                    target_mac = self.ip_to_mac.get(dst_ip, 'ff:ff:ff:ff:ff:ff')
                    actions = [
                        parser.OFPActionSetField(eth_src=self.gateway_mac),
                        parser.OFPActionSetField(eth_dst=target_mac),
                        parser.OFPActionOutput(out_port)
                    ]

                    if pkt_icmp:
                        if pkt_icmp.type == 8:
                            icmp_name = 'echo-request'
                        elif pkt_icmp.type == 0:
                            icmp_name = 'echo-reply'
                        else:
                            icmp_name = f'icmp-type-{pkt_icmp.type}'

                        self.logger.info(
                            '[S1 PING] %s | src_ip=%s src_mac=%s in_port=%s -> out_port=%s -> dst_ip=%s dst_mac=%s',
                            icmp_name, src_ip, eth.src, in_port, out_port, dst_ip, target_mac
                        )

                        out = parser.OFPPacketOut(
                            datapath=datapath,
                            buffer_id=ofp.OFP_NO_BUFFER,
                            in_port=in_port,
                            actions=actions,
                            data=msg.data
                        )
                        datapath.send_msg(out)
                        return

                    self.logger.info(
                        '[S1 ROUTING] In:%s -> Out:Port %s | %s -> %s',
                        in_port, out_port, src_ip, dst_ip
                    )

                    match_subnet = parser.OFPMatch(
                        eth_type=0x0800,
                        ipv4_dst=(self._get_subnet_prefix(dst_ip), '255.255.255.0')
                    )
                    self.add_flow(datapath, 100, match_subnet, actions)

                    out = parser.OFPPacketOut(
                        datapath=datapath,
                        buffer_id=ofp.OFP_NO_BUFFER,
                        in_port=in_port,
                        actions=actions,
                        data=msg.data
                    )
                    datapath.send_msg(out)
                    return

            out_port_l2 = self.mac_to_port[datapath.id].get(eth.dst)
            if out_port_l2:
                actions = [parser.OFPActionOutput(out_port_l2)]
                out = parser.OFPPacketOut(
                    datapath=datapath,
                    buffer_id=ofp.OFP_NO_BUFFER,
                    in_port=in_port,
                    actions=actions,
                    data=msg.data
                )
                datapath.send_msg(out)
            else:
                self._handle_flood(datapath, in_port, msg.data)

    def _get_l3_out_port(self, dst_ip):
        if dst_ip.startswith('10.0.1.'):
            return 1
        if dst_ip.startswith('10.0.3.'):
            return 2
        if dst_ip.startswith('10.0.5.'):
            return 3
        return None

    def _get_subnet_prefix(self, ip):
        parts = ip.split('.')
        return f'{parts[0]}.{parts[1]}.{parts[2]}.0'

    def _handle_arp_reply(self, datapath, port, dst_mac, gateway_ip):
        parser = datapath.ofproto_parser
        ofp = datapath.ofproto
        pkt = packet.Packet()
        pkt.add_protocol(ethernet.ethernet(dst=dst_mac, src=self.gateway_mac, ethertype=0x0806))
        pkt.add_protocol(
            arp.arp(
                opcode=arp.ARP_REPLY,
                src_mac=self.gateway_mac,
                src_ip=gateway_ip,
                dst_mac=dst_mac,
                dst_ip=gateway_ip
            )
        )
        pkt.serialize()
        actions = [parser.OFPActionOutput(port)]
        out = parser.OFPPacketOut(
            datapath=datapath,
            buffer_id=ofp.OFP_NO_BUFFER,
            in_port=ofp.OFPP_CONTROLLER,
            actions=actions,
            data=pkt.data
        )
        datapath.send_msg(out)

    def _handle_flood(self, datapath, in_port, data):
        parser = datapath.ofproto_parser
        ofp = datapath.ofproto
        actions = [parser.OFPActionOutput(ofp.OFPP_FLOOD)]
        out = parser.OFPPacketOut(
            datapath=datapath,
            buffer_id=ofp.OFP_NO_BUFFER,
            in_port=in_port,
            actions=actions,
            data=data
        )
        datapath.send_msg(out)

    def _monitor(self):
        while True:
            hub.sleep(15)
            if 1 in self.datapaths:
                dp = self.datapaths[1]
                req = dp.ofproto_parser.OFPFlowStatsRequest(dp)
                dp.send_msg(req)

    @set_ev_cls(ofp_event.EventOFPFlowStatsReply, MAIN_DISPATCHER)
    def _flow_stats_reply_handler(self, ev):
        if ev.msg.datapath.id != 1:
            return

        self.logger.info("=== S1 Flow Stats ===")
        for stat in sorted(ev.msg.body, key=lambda s: s.priority, reverse=True):
            if stat.priority > 0:
                self.logger.info(
                    "prio=%s | pkts=%s | bytes=%s | duration=%ss | match=%s",
                    stat.priority,
                    stat.packet_count,
                    stat.byte_count,
                    stat.duration_sec,
                    stat.match
                )