NODES = {
  "edge-01" => { ip: "192.168.56.11", memory: 1024 },
  "app-01"  => { ip: "192.168.56.12", memory: 1536 },
  "mon-01"  => { ip: "192.168.56.13", memory: 1536 }
}

Vagrant.configure("2") do |config|
  config.vm.box = "bento/ubuntu-24.04"
  config.vm.box_version = "202510.26.0"
  config.vm.synced_folder ".", "/vagrant", disabled: true

  NODES.each do |name, node|
    config.vm.define name do |machine|
      machine.vm.hostname = name
      machine.vm.network "private_network", ip: node[:ip]

      machine.vm.provider "virtualbox" do |vb|
        vb.name = "homelab-#{name}"
        vb.memory = node[:memory]
        vb.cpus = 1
      end
    end
  end
end