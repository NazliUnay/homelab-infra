NODES = {
  "edge-01" => { ip: "192.168.56.11", service_ip: "10.10.20.11", memory: 768 },
  "edge-02" => { ip: "192.168.56.14", service_ip: "10.10.20.14", memory: 768 },
  "app-01"  => { ip: "192.168.56.12", service_ip: "10.10.20.12", memory: 1536 },
  "mon-01"  => { ip: "192.168.56.13", service_ip: "10.10.20.13", memory: 1536 }
}

ANSIBLE_KEY = File.read(File.expand_path("~/.ssh/homelab.pub")).strip

Vagrant.configure("2") do |config|
  config.vm.box = "bento/ubuntu-24.04"
  config.vm.box_version = "202510.26.0"
  config.vm.synced_folder ".", "/vagrant", disabled: true

  config.vm.provision "shell", args: [ANSIBLE_KEY], inline: <<~SHELL
    keys=/home/vagrant/.ssh/authorized_keys
    grep -qxF "$1" "$keys" || printf '\\n%s\\n' "$1" >> "$keys"
  SHELL

  NODES.each do |name, node|
    config.vm.define name do |machine|
      machine.vm.hostname = name
      machine.vm.network "private_network", ip: node[:ip]
      machine.vm.network "private_network",
        ip: node[:service_ip],
        virtualbox__intnet: "homelab-service"

      machine.vm.provider "virtualbox" do |vb|
        vb.name = "homelab-#{name}"
        vb.memory = node[:memory]
        vb.cpus = 1
      end
    end
  end
end