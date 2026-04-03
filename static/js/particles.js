class ParticleBackground {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.dpr = window.devicePixelRatio || 1;
    this.resize();
    window.addEventListener('resize', () => this.resize());
    this.particles = Array.from({ length: this.count() }, () => this.create());
    requestAnimationFrame(() => this.frame());
  }
  count() {
    return Math.round((window.innerWidth * window.innerHeight) / 15000);
  }
  resize() {
    const w = window.innerWidth;
    const h = window.innerHeight;
    this.canvas.width = w * this.dpr;
    this.canvas.height = h * this.dpr;
    this.canvas.style.width = w + 'px';
    this.canvas.style.height = h + 'px';
    this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    this.particles = Array.from({ length: this.count() }, () => this.create());
  }
  create() {
    return {
      x: Math.random() * window.innerWidth,
      y: Math.random() * window.innerHeight,
      vx: (Math.random() - 0.5) * 0.5,
      vy: (Math.random() - 0.5) * 0.5,
      r: Math.random() * 2 + 0.5
    };
  }
  update(p) {
    p.x += p.vx;
    p.y += p.vy;
    const w = window.innerWidth;
    const h = window.innerHeight;
    if (p.x < -p.r) p.x = w + p.r;
    if (p.y < -p.r) p.y = h + p.r;
    if (p.x > w + p.r) p.x = -p.r;
    if (p.y > h + p.r) p.y = -p.r;
  }
  draw(p) {
    this.ctx.beginPath();
    this.ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
    this.ctx.fillStyle = 'rgba(255,255,255,0.7)';
    this.ctx.fill();
  }
  frame() {
    this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    for (const p of this.particles) {
      this.update(p);
      this.draw(p);
    }
    requestAnimationFrame(() => this.frame());
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const canvas = document.getElementById('bg-webgl');
  if (canvas) {
    new ParticleBackground(canvas);
  }
});
