import numpy as np
rng=np.random.default_rng(7)
def est(x,fs,n,win='none'):
    x=x[:n]-x[:n].mean()
    if win=='hann': x=x*np.hanning(n)
    m=np.abs(np.fft.rfft(x)); fr=np.fft.rfftfreq(n,1/fs)
    b=np.where((fr>=1)&(fr<=20))[0]; k=b[np.argmax(m[b])]
    a,bb,c=m[k-1],m[k],m[k+1]
    if win=='hann':  # log-parabolic works better for smooth windows
        a,bb,c=np.log(a),np.log(bb),np.log(c)
    d=a-2*bb+c; dl=0.5*(a-c)/d if d!=0 else 0
    return (k+dl)*fs/n
def sig(f,fs,n,amp,noise):
    t=np.arange(n)/fs; ph=rng.uniform(0,2*np.pi)
    return amp*np.sin(2*np.pi*f*t+ph)+0.01+rng.normal(0,noise,n)
cfgs=[('256 rect @100Hz',100,256,'none'),('256 hann @100Hz',100,256,'hann'),('512 rect @100Hz',100,512,'none'),('256 rect @50Hz',50,256,'none')]
amp=0.006
print('--- A) bias vs true freq (no noise), max abs error over 3-18 Hz')
for name,fs,n,w in cfgs:
    e=[est(sig(f,fs,n,amp,0),fs,n,w)-f for f in np.arange(3,18,0.05)]
    print(f'{name:18s} max {np.max(np.abs(e)):.3f}  mean {np.mean(np.abs(e)):.3f}')
for noise in (0.001,0.002,0.004):
    print(f'--- B) noise sd={noise} g (amp {amp}), 2000 trials, f0 random in 5-12 Hz, shift test')
    for name,fs,n,w in cfgs:
        sd=[];ok={0.10:[],0.15:[],0.40:[]};fa=[]
        for _ in range(2000):
            f0=rng.uniform(5,12)
            e0=est(sig(f0,fs,n,amp,noise),fs,n,w)-f0
            sd.append(e0)
            fa.append(abs(e0)>0.075)   # false alarm for 0.15 threshold at half step
            for s in ok:
                e1=est(sig(f0-s,fs,n,amp,noise),fs,n,w)-(f0-s)
                # residual-style test: measured drop vs reference measured at f0
                ok[s].append((est(sig(f0,fs,n,amp,noise),fs,n,w)-est(sig(f0-s,fs,n,amp,noise),fs,n,w))>s/2)
        print(f'{name:18s} err sd {np.std(sd):.3f} | detect drop 0.10:{np.mean(ok[0.10])*100:5.1f}% 0.15:{np.mean(ok[0.15])*100:5.1f}% 0.40:{np.mean(ok[0.40])*100:5.1f}% | false-alarm {np.mean(fa)*100:4.1f}%')
