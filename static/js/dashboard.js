(() => {
  const parse = id => { const node = document.getElementById(id); try { return node ? JSON.parse(node.textContent) : []; } catch (_) { return []; } };
  const money = value => new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR', maximumFractionDigits: 0}).format(Number(value || 0));
  const bars = (id, data, keys, colors) => {
    const chart = document.getElementById(id);
    if (!chart || !data.length) return;
    chart.innerHTML = '';
    const max = Math.max(...data.flatMap(row => keys.map(key => Number(row[key] || 0))), 1);
    chart.style.cssText = 'display:flex;align-items:end;gap:8px;min-height:170px;overflow:auto';
    data.forEach(row => {
      const group = document.createElement('a');
      if (row.status) {
        group.href = '?approval_status=' + encodeURIComponent(row.status);
      } else if (row.grade) {
        group.href = '?risk_grade=' + encodeURIComponent(row.grade);
      } else if (id === 'dpdAgingChart') {
        group.href = '?dpd_bucket=' + encodeURIComponent(row.label);
      } else {
        const parsedMonth = new Date('1 ' + row.label);
        if (!Number.isNaN(parsedMonth.getTime())) {
        const from = parsedMonth.toISOString().slice(0, 7) + '-01';
        const end = new Date(parsedMonth.getFullYear(), parsedMonth.getMonth() + 1, 0).toISOString().slice(0, 10);
        group.href = '?from_date=' + from + '&to_date=' + end;
        }
      }
      group.style.cssText = 'flex:1;min-width:54px;height:150px;display:flex;align-items:end;gap:2px;position:relative;color:inherit;text-decoration:none';
      keys.forEach((key, i) => {
        const bar = document.createElement('div');
        bar.style.cssText = 'flex:1;background:' + colors[i] + ';height:' + Math.max(Number(row[key] || 0) / max * 100, 2) + '%;border-radius:4px 4px 0 0';
        bar.title = row.label + ': ' + key + ' ' + money(row[key]);
        group.appendChild(bar);
      });
      const label = document.createElement('small');
      label.textContent = row.label;
      label.style.cssText = 'position:absolute;bottom:-22px;font-size:10px;white-space:nowrap';
      group.appendChild(label); chart.appendChild(group);
    });
  };
  const recovery = parse('recovery-months');
  bars('recoveryChart', recovery, ['collected', 'overdue'], ['#0f766e', '#ef4444']);
  const caption = document.getElementById('recoveryCaption');
  if (caption && recovery.length) caption.textContent = 'Green = collected, red = overdue. Hover bars for amounts.';
  bars('principalInterestChart', parse('principal-interest-data'), ['principal', 'interest'], ['#2563eb', '#f59e0b']);
  bars('cashFlowChart', parse('cash-flow-data'), ['disbursed', 'collected'], ['#7c3aed', '#0f766e']);
  bars('approvalFunnelChart', parse('approval-funnel-data'), ['count'], ['#0f766e']);
  const aging = parse('dpd-aging-data');
  const agingChart = document.getElementById('dpdAgingChart');
  if (agingChart && aging.length) {
    const total = Math.max(aging.reduce((sum, row) => sum + Number(row.count || 0), 0), 1);
    agingChart.innerHTML = '';
    agingChart.style.cssText = 'display:flex;min-height:34px;width:100%;gap:2px;align-items:stretch';
    aging.forEach(row => {
      const segment = document.createElement('a');
      segment.href = '?dpd_bucket=' + encodeURIComponent(row.label);
      segment.title = row.label + ': ' + row.count + ' installments, ' + money(row.amount);
      segment.textContent = row.label;
      segment.style.cssText = 'display:flex;align-items:center;justify-content:center;min-width:38px;width:' + Math.max(Number(row.count || 0) / total * 100, 8) + '%;background:#ef4444;color:white;border-radius:4px;font-size:10px;text-decoration:none';
      agingChart.appendChild(segment);
    });
  }
  const investorData = parse('investor-risk-data');
  bars('investorRiskChart', investorData && investorData.risk ? investorData.risk : [], ['amount', 'return'], ['#2563eb', '#f59e0b']);
  const heatmap = document.getElementById('paymentHeatmap');
  const heatData = parse('payment-heatmap-data');
  if (heatmap) {
    const max = Math.max(...heatData.map(row => Number(row.collected || 0)), 1);
    heatData.forEach(row => {
      const cell = document.createElement('a');
      cell.href = '?from_date=' + row.date + '&to_date=' + row.date;
      cell.title = row.label + ': collected ' + money(row.collected) + ', overdue ' + row.overdue;
      cell.textContent = new Date(row.date + 'T00:00:00').getDate();
      cell.style.cssText = 'padding:8px 2px;text-align:center;border-radius:4px;background:rgba(15,118,110,' + (0.12 + Math.min(Number(row.collected || 0) / max, 1) * 0.78) + ');font-size:11px';
      heatmap.appendChild(cell);
    });
  }
  const compact = document.getElementById('compactToggle');
  if (compact) {
    const key = 'loan-dashboard-compact';
    if (localStorage.getItem(key) === '1') document.body.classList.add('dashboard-compact');
    compact.addEventListener('click', () => { document.body.classList.toggle('dashboard-compact'); localStorage.setItem(key, document.body.classList.contains('dashboard-compact') ? '1' : '0'); });
  }
  const theme = document.getElementById('dashboardThemeToggle');
  if (theme) {
    const key = 'loan-dashboard-theme';
    const apply = mode => {
      document.documentElement.setAttribute('data-theme', mode);
      theme.textContent = mode === 'dark' ? 'Light mode' : 'Dark mode';
    };
    apply(localStorage.getItem(key) || document.documentElement.getAttribute('data-theme') || 'light');
    theme.addEventListener('click', () => {
      const mode = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      localStorage.setItem(key, mode); apply(mode);
    });
  }
  const live = document.getElementById('dashboardLive');
  const refresh = async () => {
    if (!live) return;
    try {
      const response = await fetch('/dashboard/refresh/', {headers: {'X-Requested-With': 'XMLHttpRequest'}});
      if (!response.ok) throw new Error('refresh failed');
      const data = await response.json();
      live.textContent = 'Live · ' + new Date(data.last_updated).toLocaleTimeString();
    } catch (_) { live.textContent = 'Refresh unavailable'; }
  };
  refresh();
  if (live) window.setInterval(refresh, 60000);
})();
