Vagrant.configure("2") do |config|
  config.vm.box = "bento/ubuntu-24.04"
  config.vm.synced_folder ".", "/vagrant", disabled: true

  config.vm.define "edge-01" do |edge|
    edge.vm.hostname = "edge-01"
    edge.vm.network "private_network", ip: "192.168.56.11"

    edge.vm.provider "virtualbox" do |vb|
      vb.name = "homelab-edge-01"
      vb.memory = 1024
      vb.cpus = 1
    end
  end
end
