# Hosting

On any small VPS (Ubuntu/Debian, 1 vCPU is enough):

```bash
sudo mkdir -p /opt/prop-strategy && cd /opt/prop-strategy
sudo git clone https://github.com/richardtise/prop-strategy.git .
python3 lab/paper.py --once          # smoke test
sudo cp deploy/paper.service deploy/recorder.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now paper recorder
journalctl -u paper -f
```

`paper.py` only needs outbound HTTPS/WSS to Hyperliquid — no keys, no inbound ports.
Data lives in `lab/paper.db`. Back it up or copy it off the box weekly:

```bash
scp user@host:/opt/prop-strategy/lab/paper.db ./paper.db
python3 lab/paper.py --report
```
