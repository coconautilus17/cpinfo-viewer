"""Synthetic objects_5_0.C / rulebases_5_0.fws in Check Point's C format (invented names and addresses)."""

OBJECTS_C = '''(
	:anyobj (Any
		:color (Blue)
	)
	:network_objects (
		: (web-srv
			:AdminInfo (
				:chkpf_uid ("{11111111-0000-0000-0000-000000000001}")
				:ClassName (host_plain)
			)
			:ipaddr (10.1.1.10)
			:comments ("public web server")
			:color (black)
			:type (host)
		)
		: (web-srv-old
			:AdminInfo (
				:chkpf_uid ("{11111111-0000-0000-0000-000000000002}")
				:ClassName (host_plain)
			)
			:ipaddr (10.1.1.10)
			:comments ("duplicate of web-srv")
			:type (host)
		)
		: (db-srv
			:AdminInfo (
				:ClassName (host_plain)
			)
			:ipaddr (10.1.1.20)
			:type (host)
		)
		: (net-dmz
			:AdminInfo (
				:ClassName (network)
			)
			:ipaddr (10.1.1.0)
			:netmask (255.255.255.0)
			:type (network)
		)
		: (net-dmz-copy
			:AdminInfo (
				:ClassName (network)
			)
			:ipaddr (10.1.1.0)
			:netmask (255.255.255.0)
			:type (network)
		)
		: (net-dmz-wide
			:AdminInfo (
				:ClassName (network)
			)
			:ipaddr (10.1.1.0)
			:netmask (255.255.0.0)
			:type (network)
		)
		: (range-a
			:AdminInfo (
				:ClassName (address_range)
			)
			:ipaddr_first (10.2.0.1)
			:ipaddr_last (10.2.0.50)
			:type (machines_range)
		)
		: (servers
			:AdminInfo (
				:ClassName (network_object_group)
			)
			: (ReferenceObject
				:Name (web-srv)
				:Table (network_objects)
				:Uid ("{11111111-0000-0000-0000-000000000001}")
			)
			: (ReferenceObject
				:Name (db-srv)
				:Table (network_objects)
			)
			:type (group)
		)
		: (gw-1
			:AdminInfo (
				:ClassName (gateway_ckp)
			)
			:ipaddr (192.0.2.1)
			:interfaces (
				: (
					:ipaddr (10.1.1.1)
					:netmask (255.255.255.0)
					:officialname (eth1)
				)
			)
			:type (gateway)
		)
	)
	:services (
		: (https
			:AdminInfo (
				:ClassName (tcp_service)
			)
			:port (443)
			:type (Tcp)
		)
		: (ssh
			:AdminInfo (
				:ClassName (tcp_service)
			)
			:port (22)
			:comments ("Secure Shell ( remote login )")
			:type (Tcp)
		)
	)
)
'''

RULEBASES_FWS = '''(
	:rule-base ("##Standard"
		:AdminInfo (
			:ClassName (firewall_policy)
		)
		:rule (
			:AdminInfo (
				:ClassName (security_rule)
			)
			:action (
				: (accept
					:AdminInfo (
						:ClassName (accept_action)
					)
					:type (accept)
				)
			)
			:comments ("allow web")
			:disabled (false)
			:dst (
				:AdminInfo (
					:ClassName (rule_destination)
				)
				:compound ()
				:op ()
				: (ReferenceObject
					:Name (servers)
					:Table (network_objects)
				)
			)
			:name (Web)
			:services (
				:AdminInfo (
					:ClassName (rule_services)
				)
				:op ()
				: (ReferenceObject
					:Name (https)
					:Table (services)
				)
			)
			:src (
				:AdminInfo (
					:ClassName (rule_source)
				)
				:op ()
				: (Any
					:color (Blue)
				)
			)
			:track (
				: (Log)
			)
		)
		:rule (
			:action (
				: (drop
					:type (drop)
				)
			)
			:disabled (true)
			:dst (
				: (Any)
			)
			:name (Cleanup)
			:services (
				: (Any)
			)
			:src (
				: (Any)
			)
			:track (
				: (None)
			)
		)
	)
)
'''
