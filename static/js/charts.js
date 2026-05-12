class Chart {
    constructor(canvas, config) {
        this.canvas = canvas;
        this.ctx = canvas.getContext("2d");
        this.config = config;
        this.draw();
    }

    draw() {
        const type = this.config.type;
        if (type === "line") this.drawLine();
        if (type === "bar") this.drawBar();
        if (type === "doughnut") this.drawDoughnut();
    }

    setupCanvas() {
        const rect = this.canvas.getBoundingClientRect();
        const scale = window.devicePixelRatio || 1;
        this.canvas.width = rect.width * scale;
        this.canvas.height = rect.height * scale;
        this.ctx.scale(scale, scale);
        return { width: rect.width, height: rect.height };
    }

    drawLine() {
        const { width, height } = this.setupCanvas();
        const labels = this.config.data.labels;
        const data = this.config.data.datasets[0].data.map(Number);
        const max = Math.max(...data, 1);
        const pad = 28;
        const plotWidth = width - pad * 2;
        const plotHeight = height - pad * 2;
        const ctx = this.ctx;

        ctx.clearRect(0, 0, width, height);
        ctx.strokeStyle = "#d8dee9";
        ctx.beginPath();
        ctx.moveTo(pad, pad);
        ctx.lineTo(pad, height - pad);
        ctx.lineTo(width - pad, height - pad);
        ctx.stroke();

        if (!data.length) {
            this.emptyText("No sales yet");
            return;
        }

        const points = data.map((value, index) => ({
            x: pad + (plotWidth * index) / Math.max(data.length - 1, 1),
            y: height - pad - (value / max) * plotHeight,
        }));

        ctx.fillStyle = "rgba(34,111,84,.12)";
        ctx.beginPath();
        ctx.moveTo(points[0].x, height - pad);
        points.forEach((point) => ctx.lineTo(point.x, point.y));
        ctx.lineTo(points[points.length - 1].x, height - pad);
        ctx.closePath();
        ctx.fill();

        ctx.strokeStyle = "#226f54";
        ctx.lineWidth = 3;
        ctx.beginPath();
        points.forEach((point, index) => {
            if (index === 0) ctx.moveTo(point.x, point.y);
            else ctx.lineTo(point.x, point.y);
        });
        ctx.stroke();

        ctx.fillStyle = "#6b7280";
        ctx.font = "12px system-ui";
        ctx.fillText(labels[0] || "", pad, height - 8);
        ctx.fillText(labels[labels.length - 1] || "", Math.max(pad, width - 110), height - 8);
    }

    drawBar() {
        const { width, height } = this.setupCanvas();
        const labels = this.config.data.labels;
        const data = this.config.data.datasets[0].data.map(Number);
        const max = Math.max(...data, 1);
        const ctx = this.ctx;
        const rowHeight = Math.max(26, (height - 20) / Math.max(data.length, 1));

        ctx.clearRect(0, 0, width, height);
        if (!data.length) {
            this.emptyText("No products yet");
            return;
        }

        data.forEach((value, index) => {
            const y = 12 + index * rowHeight;
            const barWidth = ((width - 150) * value) / max;
            ctx.fillStyle = "#eff6ff";
            ctx.fillRect(130, y, width - 150, rowHeight - 8);
            ctx.fillStyle = "#3b82f6";
            ctx.fillRect(130, y, barWidth, rowHeight - 8);
            ctx.fillStyle = "#1f2937";
            ctx.font = "12px system-ui";
            ctx.fillText(String(labels[index]).slice(0, 18), 6, y + 16);
            ctx.fillText(String(value), 136 + barWidth, y + 16);
        });
    }

    drawDoughnut() {
        const { width, height } = this.setupCanvas();
        const labels = this.config.data.labels;
        const data = this.config.data.datasets[0].data.map(Number);
        const colors = this.config.data.datasets[0].backgroundColor;
        const total = data.reduce((sum, value) => sum + value, 0);
        const ctx = this.ctx;
        const cx = width / 2;
        const cy = height / 2 - 6;
        const radius = Math.min(width, height) / 3;
        let start = -Math.PI / 2;

        ctx.clearRect(0, 0, width, height);
        if (!total) {
            this.emptyText("No tickets yet");
            return;
        }

        data.forEach((value, index) => {
            const angle = (value / total) * Math.PI * 2;
            ctx.beginPath();
            ctx.moveTo(cx, cy);
            ctx.arc(cx, cy, radius, start, start + angle);
            ctx.closePath();
            ctx.fillStyle = colors[index] || "#3b82f6";
            ctx.fill();
            start += angle;
        });

        ctx.beginPath();
        ctx.fillStyle = "#fff";
        ctx.arc(cx, cy, radius * .58, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "#6b7280";
        ctx.font = "12px system-ui";
        labels.forEach((label, index) => {
            ctx.fillStyle = colors[index] || "#3b82f6";
            ctx.fillRect(12, height - 46 + index * 16, 9, 9);
            ctx.fillStyle = "#1f2937";
            ctx.fillText(`${label}: ${data[index]}`, 28, height - 38 + index * 16);
        });
    }

    emptyText(text) {
        const rect = this.canvas.getBoundingClientRect();
        this.ctx.fillStyle = "#6b7280";
        this.ctx.font = "14px system-ui";
        this.ctx.fillText(text, 20, rect.height / 2);
    }
}
