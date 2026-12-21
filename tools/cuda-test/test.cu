#include <cstdio>
#include <cuda_runtime.h>
int main(){
  int n=0, dev=0; cudaGetDeviceCount(&n);
  if(n<1){printf("no devices\n");return 1;}
  cudaDeviceProp p; cudaGetDeviceProperties(&p,0);
  printf("devices=%d name=%s cc=%d.%d smem/block=%zu vram=%.0fMB\n",n,p.name,p.major,p.minor,p.sharedMemPerBlock,(double)p.totalGlobalMem/1048576.0);
  return 0;
}
